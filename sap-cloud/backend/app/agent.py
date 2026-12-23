from __future__ import annotations

import json
import math
import os
import re
from dataclasses import dataclass
from typing import Any

import httpx
from pydantic import BaseModel, ConfigDict, Field, ValidationError

from sap_cloud_shared import StructuralModel

from .analysis import linear_static_detailed, modal_analysis_detailed
from .design import AISC_W_SHAPES, check_steel_member, optimize_steel_section
from .nonlinear import p_delta
from .postprocess import design_demands
from .s2k import parse_s2k


class AgentMessage(BaseModel):
    model_config = ConfigDict(extra="forbid")
    role: str
    content: str


class AgentResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")
    message: str
    model: StructuralModel | None = None
    tools_invoked: list[str] = Field(default_factory=list)
    citations: list[str] = Field(default_factory=list)
    analysis_summary: dict[str, Any] | None = None
    design_checks: list[dict[str, Any]] = Field(default_factory=list)
    provider_used: str = "deterministic"
    intent: str = "unknown"


@dataclass(frozen=True)
class LLMConfig:
    provider: str
    api_key: str
    model: str
    base_url: str


def resolve_llm_config() -> LLMConfig | None:
    provider = os.getenv("SAP_LLM_PROVIDER", "").strip().lower()
    api_key = os.getenv("SAP_LLM_API_KEY", "").strip()

    provider_key_env = {
        "openai": "OPENAI_API_KEY",
        "gemini": "GEMINI_API_KEY",
        "anthropic": "ANTHROPIC_API_KEY",
        "openrouter": "OPENROUTER_API_KEY",
    }

    if not provider:
        for candidate, env_name in provider_key_env.items():
            candidate_key = os.getenv(env_name, "").strip()
            if candidate_key:
                provider = candidate
                api_key = api_key or candidate_key
                break
    elif not api_key and provider in provider_key_env:
        api_key = os.getenv(provider_key_env[provider], "").strip()

    if not provider or not api_key:
        return None

    default_models = {
        "openai": "gpt-4o-mini",
        "gemini": "gemini-3.5-flash-lite",
        "anthropic": "claude-3-5-sonnet-latest",
        "openrouter": "openai/gpt-4o-mini",
    }
    default_urls = {
        "openai": "https://api.openai.com/v1/chat/completions",
        "openrouter": "https://openrouter.ai/api/v1/chat/completions",
        "gemini": "https://generativelanguage.googleapis.com/v1beta/models",
        "anthropic": "https://api.anthropic.com/v1/messages",
    }
    return LLMConfig(
        provider=provider,
        api_key=api_key,
        model=os.getenv("SAP_LLM_MODEL", default_models.get(provider, "gpt-4o-mini")).strip(),
        base_url=os.getenv("SAP_LLM_BASE_URL", default_urls.get(provider, "")).strip(),
    )


def validate_structural_sanity(model: StructuralModel) -> list[str]:
    issues: list[str] = []
    if len(model.joints) < 2:
        issues.append("Model must contain at least two joints")
    if not model.frames and not model.areas:
        issues.append("Model must contain at least one frame or area")
    restrained = sum(
        1
        for joint in model.joints
        if joint.restraint_id
        and any(restraint.fixed for restraint in model.restraints if restraint.id == joint.restraint_id)
    )
    if restrained == 0:
        issues.append("Boundary stability check: no restrained joint found")
    return issues


# ---------------------------------------------------------------------------
# Language & token matching helpers
# ---------------------------------------------------------------------------

_ID_MARKERS = {
    "buat", "buatkan", "bikin", "ganti", "ubah", "beban", "lantai", "bentang",
    "tinggi", "apa", "itu", "kenapa", "mengapa", "jelaskan", "terangkan", "gaya",
    "balok", "kolom", "dengan", "dan", "yang", "jadi", "menjadi", "tolong",
    "berapa", "bagaimana", "tampilkan", "hitung", "analisis", "analisa", "cek",
    "periksa", "semua", "lendutan", "untuk", "ini", "gagal", "aman", "tumpuan",
    "rangka", "gedung", "bangunan", "tingkat", "beton", "baja", "halo", "hai",
    "naikkan", "turunkan", "kurangi", "tambah", "perbesar", "pakai", "gunakan",
    "jadikan", "juga", "momen", "geser", "aksial", "reaksi", "frekuensi",
    "periode", "simpangan", "kuda", "kantilever", "panjang", "lebar", "ujung",
    "tengah", "titik", "terpusat", "satuan", "ringkasan", "bantuan", "ke",
    "atas", "angin", "gempa", "arah", "spektrum", "rasio", "kapasitas",
}

_WORD_NUMBERS = {
    "one": 1, "two": 2, "three": 3, "four": 4, "five": 5,
    "six": 6, "seven": 7, "eight": 8, "nine": 9, "ten": 10,
    "satu": 1, "dua": 2, "tiga": 3, "empat": 4, "lima": 5,
    "enam": 6, "tujuh": 7, "delapan": 8, "sembilan": 9, "sepuluh": 10,
}

_STEEL_MATERIAL = {
    "id": "STEEL",
    "name": "ASTM A992 Steel",
    "type": "steel",
    "elastic_modulus": 200e9,
    "shear_modulus": 77e9,
    "poisson_ratio": 0.3,
    "density": 7850.0,
}

_W_DESIG_RE = re.compile(r"\bW\s*(\d{1,2})\s*[xX×]\s*(\d{1,3})\b", re.IGNORECASE)


def _normalize_text(text: str) -> str:
    s = re.sub(r"(\d),(\d)", r"\1.\2", text)
    return s.strip()


def _replace_word_numbers(text: str) -> str:
    def _sub(match: re.Match[str]) -> str:
        word = match.group(0).lower()
        return str(_WORD_NUMBERS[word]) if word in _WORD_NUMBERS else match.group(0)

    pattern = r"\b(" + "|".join(_WORD_NUMBERS.keys()) + r")\b"
    return re.sub(pattern, _sub, text, flags=re.IGNORECASE)


def _has_token(text_lower: str, token: str) -> bool:
    if "/" in token or "-" in token or " " in token:
        return token in text_lower
    return re.search(rf"\b{re.escape(token)}\b", text_lower) is not None


def _has_any(text_lower: str, tokens: tuple[str, ...] | set[str]) -> bool:
    return any(_has_token(text_lower, tok) for tok in tokens)


def _detect_lang(prompt: str, history: list[AgentMessage] | None = None) -> str:
    words = set(re.findall(r"[a-z]+", prompt.lower()))
    if words & _ID_MARKERS:
        return "id"
    if history:
        for msg in reversed(history):
            if msg.role == "user":
                h_words = set(re.findall(r"[a-z]+", msg.content.lower()))
                if h_words & _ID_MARKERS:
                    return "id"
                return "en"
    return "en"


def _fmt_kn(val_n: float) -> str:
    return f"{val_n / 1000.0:.2f} kN"


def _fmt_knm(val_nm: float) -> str:
    return f"{val_nm / 1000.0:.2f} kN·m"


def _fmt_mm(val_m: float) -> str:
    mm = val_m * 1000.0
    if abs(mm) < 1.0:
        return f"{mm:.3f} mm"
    return f"{mm:.2f} mm"


def _fmt_hz(val_hz: float) -> str:
    return f"{val_hz:.2f} Hz"


def _fmt_s(val_s: float) -> str:
    return f"{val_s:.3f} s"


# ---------------------------------------------------------------------------
# Prompt parsing helpers & structural templates
# ---------------------------------------------------------------------------

def _to_meters(value: float, unit: str) -> float:
    return value * 0.3048 if unit.lower() in ("ft", "feet", "foot") else value


def _parse_load_value(text: str, category: str) -> float | None:
    """Parse load magnitude into SI (N/m for 'line', N for 'force', N/m2 for 'area')."""
    s = _normalize_text(text)
    if category == "line":
        m = re.search(
            r"(-?\d+(?:\.\d+)?)\s*(kN/m|N/m|kip/ft|klf|tf/m|ton/m|t/m|kgf/m|kg/m)\b",
            s,
            re.IGNORECASE,
        )
        if not m:
            return None
        val = float(m.group(1))
        unit = m.group(2).lower()
        factors = {
            "kn/m": 1000.0,
            "n/m": 1.0,
            "kip/ft": 14593.902937,
            "klf": 14593.902937,
            "tf/m": 9806.65,
            "ton/m": 9806.65,
            "t/m": 9806.65,
            "kgf/m": 9.80665,
            "kg/m": 9.80665,
        }
        return val * factors[unit]

    if category == "area":
        m = re.search(
            r"(-?\d+(?:\.\d+)?)\s*(kN/m2|kN/m²|kPa|t/m2|tf/m2|ton/m2|Pa)\b",
            s,
            re.IGNORECASE,
        )
        if not m:
            return None
        val = float(m.group(1))
        unit = m.group(2).lower()
        factors = {
            "kn/m2": 1000.0,
            "kn/m²": 1000.0,
            "kpa": 1000.0,
            "t/m2": 9806.65,
            "tf/m2": 9806.65,
            "ton/m2": 9806.65,
            "pa": 1.0,
        }
        return val * factors[unit]

    if category == "force":
        # Avoid matching per-length / per-area units
        m = re.search(
            r"(-?\d+(?:\.\d+)?)\s*(kN|N|kips?|tf|tonf?|t|kgf|kg)(?![/²a-zA-Z0-9])",
            s,
            re.IGNORECASE,
        )
        if not m:
            return None
        val = float(m.group(1))
        unit = m.group(2).lower()
        factors = {
            "kn": 1000.0,
            "n": 1.0,
            "kip": 4448.221615,
            "kips": 4448.221615,
            "tf": 9806.65,
            "ton": 9806.65,
            "tonf": 9806.65,
            "t": 9806.65,
            "kgf": 9.80665,
            "kg": 9.80665,
        }
        return val * factors[unit]

    return None


def _parse_dimensions_and_counts(prompt: str) -> dict[str, Any]:
    s = _replace_word_numbers(_normalize_text(prompt))
    out: dict[str, Any] = {
        "stories": None,
        "bays": None,
        "panels": None,
        "span": None,
        "height": None,
        "story_h": None,
        "bay_w": None,
        "length": None,
        "width": None,
        "line_load": _parse_load_value(s, "line"),
        "force_load": _parse_load_value(s, "force"),
        "area_load": _parse_load_value(s, "area"),
    }

    m = re.search(r"(\d+)\s*-?\s*(?:story|storey|stories|storeys|floors?|lantai|tingkat)\b", s, re.IGNORECASE)
    if m:
        out["stories"] = int(m.group(1))
    m = re.search(r"(\d+)\s*-?\s*(?:bays?|bentang)\b", s, re.IGNORECASE)
    if m:
        out["bays"] = int(m.group(1))
    m = re.search(r"(\d+)\s*-?\s*(?:panels?|segmen)\b", s, re.IGNORECASE)
    if m:
        out["panels"] = int(m.group(1))

    # Explicit story height / bay width patterns
    m = re.search(r"(\d+(?:\.\d+)?)\s*(m|meter|ft)\s*(?:bay|bentang)", s, re.IGNORECASE)
    if m:
        out["bay_w"] = _to_meters(float(m.group(1)), m.group(2))
    m = re.search(r"(\d+(?:\.\d+)?)\s*(m|meter|ft)\s*(?:story|storey|floor|lantai)\s*(?:height|tinggi)?", s, re.IGNORECASE)
    if m:
        out["story_h"] = _to_meters(float(m.group(1)), m.group(2))

    # Named dimensions (label followed by value)
    def _named(labels: str) -> float | None:
        pat = rf"(?:{labels})\s*(?:of|is|=|to|jadi|menjadi|ke|sebesar|:)?\s*(\d+(?:\.\d+)?)\s*(m|meter|ft)\b"
        mm = re.search(pat, s, re.IGNORECASE)
        if mm:
            return _to_meters(float(mm.group(1)), mm.group(2))
        return None

    sh = _named(r"story height|storey height|floor height|tinggi lantai")
    if sh is not None:
        out["story_h"] = sh
    bw = _named(r"bay width|bay span|lebar bentang")
    if bw is not None:
        out["bay_w"] = bw
    sp = _named(r"span|bentang")
    if sp is not None:
        out["span"] = sp
    ht = _named(r"height|tinggi|tall")
    if ht is not None and out["story_h"] is None:
        out["height"] = ht
    elif ht is not None and out["height"] is None:
        out["height"] = ht
    ln = _named(r"length|panjang")
    if ln is not None:
        out["length"] = ln
    wd = _named(r"width|lebar")
    if wd is not None:
        out["width"] = wd

    # "A m by/x B m" pattern
    m_pair = re.search(
        r"(\d+(?:\.\d+)?)\s*(m|meter|ft)?\s*(?:by|x|×)\s*(\d+(?:\.\d+)?)\s*(m|meter|ft)\b",
        s,
        re.IGNORECASE,
    )
    if m_pair:
        unit_b = m_pair.group(4)
        unit_a = m_pair.group(2) or unit_b
        if out["span"] is None:
            out["span"] = _to_meters(float(m_pair.group(1)), unit_a)
        if out["height"] is None:
            out["height"] = _to_meters(float(m_pair.group(3)), unit_b)

    # Fallback: pick unit-based lengths in order
    if out["span"] is None or out["height"] is None:
        lengths = [
            _to_meters(float(val), unit)
            for val, unit in re.findall(r"(\d+(?:\.\d+)?)\s*(m|meter|ft)(?![/²a-zA-Z0-9])", s, re.IGNORECASE)
        ]
        if lengths:
            if out["span"] is None:
                out["span"] = lengths[0]
            if out["length"] is None:
                out["length"] = lengths[0]
            if out["height"] is None and len(lengths) > 1:
                out["height"] = lengths[1]

    # Last fallback: unitless numbers excluding counts/loads/W-shapes
    if out["span"] is None and out["length"] is None:
        cleaned = _W_DESIG_RE.sub(" ", s)
        cleaned = re.sub(
            r"-?\d+(?:\.\d+)?\s*(?:kN/m2|kN/m²|kPa|kN/m|N/m|kip/ft|klf|tf/m|ton/m|t/m|kgf/m|kg/m|kN|N|kips?|tf|tonf?|kgf|kg)\b",
            " ",
            cleaned,
            flags=re.IGNORECASE,
        )
        cleaned = re.sub(
            r"\d+\s*-?\s*(?:story|storey|stories|storeys|floors?|lantai|tingkat|bays?|bentang|panels?|segmen)\b",
            " ",
            cleaned,
            flags=re.IGNORECASE,
        )
        nums = [float(v) for v in re.findall(r"\d+(?:\.\d+)?", cleaned)]
        if nums:
            out["span"] = nums[0]
            out["length"] = nums[0]
        if len(nums) > 1 and out["height"] is None:
            out["height"] = nums[1]

    return out


def _make_portal(span: float = 6.0, height: float = 3.5, w: float = 15_000.0) -> tuple[StructuralModel, dict[str, Any]]:
    span = max(0.5, float(span))
    height = max(0.5, float(height))
    w_abs = abs(float(w))
    model = StructuralModel.model_validate({
        "name": f"Portal frame {span:.2f} m x {height:.2f} m",
        "units": "SI",
        "materials": [dict(_STEEL_MATERIAL)],
        "frame_sections": [{
            "kind": "w_shape",
            "id": "W12X40",
            "material_id": "STEEL",
            "designation": "W12X40",
        }],
        "restraints": [{
            "id": "FIX",
            "fixed": [True, True, True, True, True, True],
        }],
        "joints": [
            {"id": "J1", "position": [0.0, 0.0, 0.0], "restraint_id": "FIX"},
            {"id": "J2", "position": [span, 0.0, 0.0], "restraint_id": "FIX"},
            {"id": "J3", "position": [0.0, 0.0, height]},
            {"id": "J4", "position": [span, 0.0, height]},
        ],
        "frames": [
            {"id": "C1", "joint_i_id": "J1", "joint_j_id": "J3", "section_id": "W12X40"},
            {"id": "C2", "joint_i_id": "J2", "joint_j_id": "J4", "section_id": "W12X40"},
            {"id": "B1", "joint_i_id": "J3", "joint_j_id": "J4", "section_id": "W12X40"},
        ],
        "load_patterns": [{"id": "DL", "name": "Dead", "type": "DEAD", "self_weight_multiplier": 1.0}],
        "load_cases": [{"id": "LC1", "name": "Dead", "type": "linear_static", "load_patterns": {"DL": 1.0}}],
        "frame_loads": [{
            "id": "FL1",
            "frame_id": "B1",
            "pattern_id": "DL",
            "type": "distributed",
            "direction": "V3",
            "relative_positions": [0.0, 1.0],
            "values": [-w_abs],
        }],
    })
    return model, {
        "template": "portal",
        "span_m": span,
        "height_m": height,
        "w_n_m": w_abs,
    }


def _make_multi_story(
    stories: int,
    bays: int,
    story_h: float = 3.5,
    bay_w: float = 6.0,
    w: float = 15_000.0,
) -> tuple[StructuralModel, dict[str, Any]]:
    stories = min(20, max(1, int(stories)))
    bays = min(10, max(1, int(bays)))
    story_h = max(1.0, float(story_h))
    bay_w = max(1.0, float(bay_w))
    w_abs = abs(float(w))
    if stories == 1 and bays == 1:
        return _make_portal(span=bay_w, height=story_h, w=w_abs)

    joints = []
    for k in range(stories + 1):
        for i in range(bays + 1):
            jid = f"J{k * (bays + 1) + i + 1}"
            joint: dict[str, Any] = {
                "id": jid,
                "position": [i * bay_w, 0.0, k * story_h],
            }
            if k == 0:
                joint["restraint_id"] = "FIX"
            joints.append(joint)

    frames = []
    col_idx = 1
    for k in range(1, stories + 1):
        for i in range(bays + 1):
            ji = f"J{(k - 1) * (bays + 1) + i + 1}"
            jj = f"J{k * (bays + 1) + i + 1}"
            frames.append({
                "id": f"C{col_idx}",
                "joint_i_id": ji,
                "joint_j_id": jj,
                "section_id": "W14X61",
            })
            col_idx += 1

    beam_idx = 1
    frame_loads = []
    for k in range(1, stories + 1):
        for i in range(bays):
            ji = f"J{k * (bays + 1) + i + 1}"
            jj = f"J{k * (bays + 1) + i + 2}"
            bid = f"B{beam_idx}"
            frames.append({
                "id": bid,
                "joint_i_id": ji,
                "joint_j_id": jj,
                "section_id": "W12X40",
            })
            frame_loads.append({
                "id": f"FL{beam_idx}",
                "frame_id": bid,
                "pattern_id": "DL",
                "type": "distributed",
                "direction": "V3",
                "relative_positions": [0.0, 1.0],
                "values": [-w_abs],
            })
            beam_idx += 1

    model = StructuralModel.model_validate({
        "name": f"{stories}-story {bays}-bay steel frame",
        "units": "SI",
        "materials": [dict(_STEEL_MATERIAL)],
        "frame_sections": [
            {"kind": "w_shape", "id": "W14X61", "material_id": "STEEL", "designation": "W14X61"},
            {"kind": "w_shape", "id": "W12X40", "material_id": "STEEL", "designation": "W12X40"},
        ],
        "restraints": [{"id": "FIX", "fixed": [True, True, True, True, True, True]}],
        "joints": joints,
        "frames": frames,
        "load_patterns": [{"id": "DL", "name": "Dead", "type": "DEAD", "self_weight_multiplier": 1.0}],
        "load_cases": [{"id": "LC1", "name": "Dead", "type": "linear_static", "load_patterns": {"DL": 1.0}}],
        "frame_loads": frame_loads,
    })
    return model, {
        "template": "multi_story",
        "stories": stories,
        "bays": bays,
        "story_h_m": story_h,
        "bay_w_m": bay_w,
        "w_n_m": w_abs,
    }


def _make_cantilever(
    length: float = 4.0,
    load_val: float = 10_000.0,
    is_point: bool = False,
) -> tuple[StructuralModel, dict[str, Any]]:
    length = max(0.5, float(length))
    mag = abs(float(load_val))
    fl: dict[str, Any]
    if is_point:
        fl = {
            "id": "FL1",
            "frame_id": "B1",
            "pattern_id": "DL",
            "type": "point",
            "direction": "V3",
            "relative_positions": [1.0],
            "values": [-mag],
        }
    else:
        fl = {
            "id": "FL1",
            "frame_id": "B1",
            "pattern_id": "DL",
            "type": "distributed",
            "direction": "V3",
            "relative_positions": [0.0, 1.0],
            "values": [-mag],
        }

    model = StructuralModel.model_validate({
        "name": f"Cantilever beam {length:.2f} m",
        "units": "SI",
        "materials": [dict(_STEEL_MATERIAL)],
        "frame_sections": [{
            "kind": "w_shape",
            "id": "W12X40",
            "material_id": "STEEL",
            "designation": "W12X40",
        }],
        "restraints": [{"id": "FIX", "fixed": [True, True, True, True, True, True]}],
        "joints": [
            {"id": "J1", "position": [0.0, 0.0, 0.0], "restraint_id": "FIX"},
            {"id": "J2", "position": [length, 0.0, 0.0]},
        ],
        "frames": [{"id": "B1", "joint_i_id": "J1", "joint_j_id": "J2", "section_id": "W12X40"}],
        "load_patterns": [{"id": "DL", "name": "Dead", "type": "DEAD", "self_weight_multiplier": 1.0}],
        "load_cases": [{"id": "LC1", "name": "Dead", "type": "linear_static", "load_patterns": {"DL": 1.0}}],
        "frame_loads": [fl],
    })
    return model, {
        "template": "cantilever",
        "length_m": length,
        "is_point": is_point,
        "load_si": mag,
    }


def _make_truss_2d(
    span: float = 12.0,
    height: float = 2.0,
    panels: int = 6,
    panel_load: float = 10_000.0,
) -> tuple[StructuralModel, dict[str, Any]]:
    n = min(16, max(2, int(panels)))
    span = max(1.0, float(span))
    height = max(0.5, float(height))
    p_abs = abs(float(panel_load))
    dx = span / n

    rel_i = [False, False, False, True, True, True]
    rel_j = [False, False, False, False, True, True]

    joints: list[dict[str, Any]] = []
    # Bottom chord J1..J{n+1}
    for k in range(n + 1):
        jid = f"J{k + 1}"
        if k == 0:
            rid = "PIN"
        elif k == n:
            rid = "ROLLER"
        else:
            rid = "PLANAR"
        joints.append({"id": jid, "position": [k * dx, 0.0, 0.0], "restraint_id": rid})
    # Top chord J{n+2}..J{2n+2}
    for k in range(n + 1):
        jid = f"J{n + 2 + k}"
        joints.append({"id": jid, "position": [k * dx, 0.0, height], "restraint_id": "PLANAR"})

    frames: list[dict[str, Any]] = []
    for k in range(n):
        frames.append({
            "id": f"BC{k + 1}",
            "joint_i_id": f"J{k + 1}",
            "joint_j_id": f"J{k + 2}",
            "section_id": "W8X31",
            "releases_i": list(rel_i),
            "releases_j": list(rel_j),
        })
        frames.append({
            "id": f"TC{k + 1}",
            "joint_i_id": f"J{n + 2 + k}",
            "joint_j_id": f"J{n + 3 + k}",
            "section_id": "W8X31",
            "releases_i": list(rel_i),
            "releases_j": list(rel_j),
        })
    for k in range(n + 1):
        frames.append({
            "id": f"V{k + 1}",
            "joint_i_id": f"J{k + 1}",
            "joint_j_id": f"J{n + 2 + k}",
            "section_id": "W8X31",
            "releases_i": list(rel_i),
            "releases_j": list(rel_j),
        })
    for k in range(n):
        if k < n / 2:
            ji, jj = f"J{n + 2 + k}", f"J{k + 2}"
        else:
            ji, jj = f"J{k + 1}", f"J{n + 3 + k}"
        frames.append({
            "id": f"D{k + 1}",
            "joint_i_id": ji,
            "joint_j_id": jj,
            "section_id": "W8X31",
            "releases_i": list(rel_i),
            "releases_j": list(rel_j),
        })

    joint_loads: list[dict[str, Any]] = []
    for k in range(n + 1):
        fz = -p_abs * 0.5 if (k == 0 or k == n) else -p_abs
        joint_loads.append({
            "id": f"JL{k + 1}",
            "joint_id": f"J{n + 2 + k}",
            "pattern_id": "DL",
            "values": [0.0, 0.0, fz, 0.0, 0.0, 0.0],
        })

    model = StructuralModel.model_validate({
        "name": f"2D Pratt truss {span:.2f} m ({n} panels)",
        "units": "SI",
        "materials": [dict(_STEEL_MATERIAL)],
        "frame_sections": [{
            "kind": "w_shape",
            "id": "W8X31",
            "material_id": "STEEL",
            "designation": "W8X31",
        }],
        "restraints": [
            {"id": "PIN", "fixed": [True, True, True, True, True, True]},
            {"id": "ROLLER", "fixed": [False, True, True, True, True, True]},
            {"id": "PLANAR", "fixed": [False, True, False, True, True, True]},
        ],
        "joints": joints,
        "frames": frames,
        "load_patterns": [{"id": "DL", "name": "Dead", "type": "DEAD", "self_weight_multiplier": 0.0}],
        "load_cases": [{"id": "LC1", "name": "Dead", "type": "linear_static", "load_patterns": {"DL": 1.0}}],
        "joint_loads": joint_loads,
    })
    return model, {
        "template": "truss_2d",
        "span_m": span,
        "height_m": height,
        "panels": n,
        "panel_load_n": p_abs,
    }


def _make_truss_3d(
    span: float = 12.0,
    height: float = 2.0,
    width: float = 3.0,
    panels: int = 6,
    panel_load: float = 10_000.0,
) -> tuple[StructuralModel, dict[str, Any]]:
    n = min(12, max(2, int(panels)))
    span = max(1.0, float(span))
    height = max(0.5, float(height))
    width = max(0.5, float(width))
    p_abs = abs(float(panel_load))
    dx = span / n
    offset = 2 * n + 2

    rel_i = [False, False, False, True, True, True]
    rel_j = [False, False, False, False, True, True]

    def _bot(plane: int, k: int) -> str:
        return f"J{plane * offset + k + 1}"

    def _top(plane: int, k: int) -> str:
        return f"J{plane * offset + n + 2 + k}"

    joints: list[dict[str, Any]] = []
    for plane, y_coord in ((0, 0.0), (1, width)):
        for k in range(n + 1):
            if k == 0:
                rid = "PIN"
            elif k == n:
                rid = "ROLLER"
            else:
                rid = "SPACE"
            joints.append({"id": _bot(plane, k), "position": [k * dx, y_coord, 0.0], "restraint_id": rid})
        for k in range(n + 1):
            joints.append({"id": _top(plane, k), "position": [k * dx, y_coord, height], "restraint_id": "SPACE"})

    frames: list[dict[str, Any]] = []

    def _add_bar(fid: str, ji: str, jj: str) -> None:
        frames.append({
            "id": fid,
            "joint_i_id": ji,
            "joint_j_id": jj,
            "section_id": "W8X31",
            "releases_i": list(rel_i),
            "releases_j": list(rel_j),
        })

    for plane, tag in ((0, "A"), (1, "B")):
        for k in range(n):
            _add_bar(f"BC{k + 1}{tag}", _bot(plane, k), _bot(plane, k + 1))
            _add_bar(f"TC{k + 1}{tag}", _top(plane, k), _top(plane, k + 1))
        for k in range(n + 1):
            _add_bar(f"V{k + 1}{tag}", _bot(plane, k), _top(plane, k))
        for k in range(n):
            if k < n / 2:
                _add_bar(f"D{k + 1}{tag}", _top(plane, k), _bot(plane, k + 1))
            else:
                _add_bar(f"D{k + 1}{tag}", _bot(plane, k), _top(plane, k + 1))

    # Transverse struts, plan bracing, and cross-frame diagonals
    for k in range(n + 1):
        _add_bar(f"TB{k + 1}", _bot(0, k), _bot(1, k))
        _add_bar(f"TT{k + 1}", _top(0, k), _top(1, k))
        _add_bar(f"X{k + 1}", _bot(0, k), _top(1, k))
    for k in range(n):
        _add_bar(f"PB{k + 1}", _bot(0, k), _bot(1, k + 1))
        _add_bar(f"PT{k + 1}", _top(0, k), _top(1, k + 1))

    joint_loads: list[dict[str, Any]] = []
    jl_idx = 1
    for plane in (0, 1):
        for k in range(n + 1):
            fz = -p_abs * 0.5 if (k == 0 or k == n) else -p_abs
            joint_loads.append({
                "id": f"JL{jl_idx}",
                "joint_id": _top(plane, k),
                "pattern_id": "DL",
                "values": [0.0, 0.0, fz, 0.0, 0.0, 0.0],
            })
            jl_idx += 1

    model = StructuralModel.model_validate({
        "name": f"3D Pratt truss {span:.2f} m x {width:.2f} m ({n} panels)",
        "units": "SI",
        "materials": [dict(_STEEL_MATERIAL)],
        "frame_sections": [{
            "kind": "w_shape",
            "id": "W8X31",
            "material_id": "STEEL",
            "designation": "W8X31",
        }],
        "restraints": [
            {"id": "PIN", "fixed": [True, True, True, True, True, True]},
            {"id": "ROLLER", "fixed": [False, True, True, True, True, True]},
            {"id": "SPACE", "fixed": [False, False, False, True, True, True]},
        ],
        "joints": joints,
        "frames": frames,
        "load_patterns": [{"id": "DL", "name": "Dead", "type": "DEAD", "self_weight_multiplier": 0.0}],
        "load_cases": [{"id": "LC1", "name": "Dead", "type": "linear_static", "load_patterns": {"DL": 1.0}}],
        "joint_loads": joint_loads,
    })
    return model, {
        "template": "truss_3d",
        "span_m": span,
        "height_m": height,
        "width_m": width,
        "panels": n,
        "panel_load_n": p_abs,
    }


def build_model_from_prompt(prompt: str) -> tuple[StructuralModel, dict[str, Any]]:
    lower = prompt.lower()
    p = _parse_dimensions_and_counts(prompt)

    is_truss = _has_any(lower, ("truss", "rangka batang", "kuda-kuda", "kuda kuda", "pratt", "warren"))
    is_3d = _has_any(lower, ("3d", "space", "ruang"))
    is_cantilever = _has_any(lower, ("cantilever", "kantilever", "overhang"))
    is_multi = (
        (p["stories"] is not None and p["stories"] > 1)
        or (p["bays"] is not None and p["bays"] > 1)
        or _has_any(lower, ("multi-story", "multistory", "multi story", "building", "gedung", "bangunan", "bertingkat"))
    )

    if is_truss:
        span = p["span"] or p["length"] or 12.0
        height = p["height"] or 2.0
        panels = p["panels"] or 6
        load_n = p["force_load"] or 10_000.0
        if is_3d:
            width = p["width"] or 3.0
            return _make_truss_3d(span=span, height=height, width=width, panels=panels, panel_load=load_n)
        return _make_truss_2d(span=span, height=height, panels=panels, panel_load=load_n)

    if is_cantilever:
        length = p["length"] or p["span"] or 4.0
        has_point_word = _has_any(lower, ("point", "tip", "titik", "ujung", "terpusat"))
        if p["force_load"] is not None and p["line_load"] is None:
            return _make_cantilever(length=length, load_val=p["force_load"], is_point=True)
        if p["line_load"] is not None:
            return _make_cantilever(length=length, load_val=p["line_load"], is_point=False)
        if has_point_word:
            return _make_cantilever(length=length, load_val=10_000.0, is_point=True)
        return _make_cantilever(length=length, load_val=10_000.0, is_point=False)

    if is_multi:
        stories = p["stories"] or 2
        bays = p["bays"] or 2
        bay_w = p["bay_w"] or p["span"] or 6.0
        story_h = p["story_h"] or p["height"] or 3.5
        w_n_m = p["line_load"] or 15_000.0
        return _make_multi_story(stories=stories, bays=bays, story_h=story_h, bay_w=bay_w, w=w_n_m)

    span = p["span"] or 6.0
    height = p["height"] or 3.5
    w_n_m = p["line_load"] or 15_000.0
    return _make_portal(span=span, height=height, w=w_n_m)


def prompt_to_structural_model(prompt: str) -> StructuralModel:
    model, _ = build_model_from_prompt(prompt)
    return model


# ---------------------------------------------------------------------------
# Knowledge base (EN + ID) — ordered from most specific to general
# ---------------------------------------------------------------------------

_CONCEPT_KB: list[tuple[str, tuple[str, ...], str, str]] = [
    (
        "p_delta",
        ("p-delta", "p delta", "pdelta", "second-order", "orde kedua"),
        "P-Delta analysis captures second-order geometric nonlinearity: axial compression (P) acting through lateral displacement (Delta) softens member stiffness (Kg) and amplifies moments and drift. This studio solves P-Delta iteratively using the 3D Euler-Bernoulli geometric stiffness matrix.",
        "Analisis P-Delta menangkap efek nonlinier geometris orde kedua: gaya aksial tekan (P) yang bekerja melalui perpindahan lateral (Delta) mengurangi kekakuan struktur (Kg) sehingga memperbesar momen dan simpangan. Studio ini menyelesaikannya secara iteratif memakai matriks kekakuan geometris Euler-Bernoulli 3D.",
    ),
    (
        "response_spectrum",
        ("response spectrum", "spektrum", "srss", "cqc"),
        "Response Spectrum Analysis estimates peak seismic demands by combining each vibration mode's spectral acceleration Sa(T) with its mass participation ratio. This studio uses ASCE 7-16 / SNI 1726:2019 spectral shapes and combines modal base shears via SRSS.",
        "Analisis Spektrum Respons memperkirakan kebutuhan gempa puncak dengan menggabungkan percepatan spektral Sa(T) tiap ragam getar dan rasio partisipasi massanya. Studio ini memakai bentuk spektrum ASCE 7-16 / SNI 1726:2019 serta kombinasi gaya geser dasar SRSS.",
    ),
    (
        "pushover",
        ("pushover", "nonlinear static", "sendi plastis", "plastic hinge"),
        "Nonlinear static pushover incrementally applies a lateral load pattern and tracks plastic hinge formation to plot base shear versus roof displacement/drift, revealing the structure's ductility and collapse mechanism.",
        "Analisis pushover statik nonlinier menerapkan pola beban lateral secara bertahap dan melacak terbentuknya sendi plastis untuk memplot kurva geser dasar terhadap simpangan atap, sehingga daktilitas dan mekanisme keruntuhan terlihat.",
    ),
    (
        "dc_ratio",
        ("d/c", "dc ratio", "demand capacity", "demand-to-capacity", "rasio", "unity check"),
        "D/C (Demand-to-Capacity) ratio compares the factored demand on a member against its design capacity. A member passes when D/C <= 1.0 and fails when D/C > 1.0. Here, steel checks use the simplified linear interaction |P|/(A·Fy) + |M|/(Fy·Ix/c) with Fy = 345 MPa.",
        "Rasio D/C (Demand-to-Capacity) membandingkan gaya dalam rencana (demand) terhadap kapasitas penampang (capacity). Elemen aman (PASS) jika D/C <= 1,0 dan gagal (FAIL) jika D/C > 1,0. Pemeriksaan baja di sini memakai interaksi linear sederhana |P|/(A·Fy) + |M|/(Fy·Ix/c) dengan Fy = 345 MPa.",
    ),
    (
        "modal",
        ("mode", "modal", "natural frequency", "frekuensi", "period", "periode", "getar", "vibration"),
        "Modal analysis solves the generalized eigenvalue problem K·phi = omega²·M·phi to find natural frequencies (f = omega / 2pi, Hz), periods (T = 1/f, s), mode shapes, and mass participation ratios. Mode 1 is typically the fundamental (longest-period) vibration mode.",
        "Analisis ragam (modal) menyelesaikan masalah nilai eigen tergeneralisasi K·phi = omega²·M·phi untuk memperoleh frekuensi alami (f, Hz), periode (T = 1/f, s), bentuk ragam, dan partisipasi massa. Mode 1 biasanya merupakan ragam fundamental dengan periode terpanjang.",
    ),
    (
        "aisc",
        ("aisc", "steel design", "desain baja", "sni 1729"),
        "AISC 360 steel checks compare axial and flexural demands to member strengths. Note: this studio currently uses a simplified linear interaction |Pu|/(A·Fy) + |Mu|/(Fy·Ix/c) with Fy = 345 MPa (no LTB or buckling reduction factors yet).",
        "Pemeriksaan baja AISC 360 membandingkan gaya aksial dan lentur terhadap kapasitas elemen. Catatan: studio ini saat ini memakai interaksi linear sederhana |Pu|/(A·Fy) + |Mu|/(Fy·Ix/c) dengan Fy = 345 MPa (belum mencakup reduksi tekuk/LTB).",
    ),
    (
        "aci",
        ("aci", "concrete", "beton", "sni 2847"),
        "ACI 318-19 reinforced concrete beam checks compute required flexural steel As (phi = 0.90) and shear stirrup spacing s from Vc and Vs (phi = 0.75, 2-leg Ø10 stirrups assumed). Use the Analysis & Design -> Design tab to run RC checks.",
        "Pemeriksaan balok beton bertulang ACI 318-19 menghitung kebutuhan tulangan lentur As (phi = 0,90) dan spasi sengkang geser s dari Vc dan Vs (phi = 0,75, asumsi sengkang 2 kaki Ø10). Gunakan tab Analysis & Design -> Design untuk menjalankannya.",
    ),
    (
        "deflection",
        ("deflection", "lendutan", "drift", "simpangan"),
        "Deflection is the translational displacement of a member or joint under load. Serviceability limits commonly check beam deflection against L/360 (live load) or L/240 (total load) and interstory drift against 0.015–0.020·h.",
        "Lendutan (deflection) adalah perpindahan translasi elemen atau titik kumpul akibat beban. Batas layan umum membandingkan lendutan balok terhadap L/360 (beban hidup) atau L/240 (beban total) serta simpangan antar lantai terhadap 0,015–0,020·h.",
    ),
    (
        "load_combination",
        ("load combination", "kombinasi beban", "lrfd", "1.2d"),
        "Load combinations factor individual load patterns for strength or serviceability checks, e.g. ASCE 7 / SNI 1727 LRFD combinations 1.4D and 1.2D + 1.6L.",
        "Kombinasi beban mengalikan pola beban dengan faktor untuk pemeriksaan kekuatan atau layan, misalnya kombinasi LRFD ASCE 7 / SNI 1727: 1,4D dan 1,2D + 1,6L.",
    ),
    (
        "supports",
        ("tumpuan", "jepit", "sendi", "rol", "fixed", "pinned", "roller", "restraint"),
        "Restraints define supported DOFs [U1, U2, U3, R1, R2, R3]: Fixed locks all 6 DOFs, Pinned locks translations (U1–U3) and allows rotation, and Roller locks vertical/transverse translation while allowing longitudinal movement.",
        "Tumpuan mengunci derajat kebebasan [U1, U2, U3, R1, R2, R3]: Jepit (Fixed) mengunci seluruh 6 DOF, Sendi (Pinned) mengunci translasi (U1–U3) dan mengizinkan rotasi, sedangkan Rol (Roller) mengizinkan pergerakan searah sumbu bebas.",
    ),
    (
        "internal_forces",
        ("bending moment", "momen", "shear force", "axial", "bmd", "sfd", "afd", "diagram"),
        "Internal frame forces follow local axes [P, V2, V3, T, M2, M3]: P is axial (AFD), V2/V3 are shears (SFD), T is torsion, and M2/M3 are bending moments (BMD). Toggle Force Diagrams in the 3D viewport after running analysis.",
        "Gaya dalam elemen rangka mengikuti sumbu lokal [P, V2, V3, T, M2, M3]: P adalah aksial (AFD), V2/V3 adalah geser (SFD), T torsi, dan M2/M3 momen lentur (BMD). Aktifkan Force Diagrams di viewport 3D setelah analisis.",
    ),
    (
        "units",
        ("satuan", "unit system"),
        "All internal calculations run in canonical SI (N, m, kg, s, K). Use the top-bar Unit Switcher (SI, kN_m_C, kip_ft_F, Tonf_m_C) to convert displayed values and .s2k exports.",
        "Seluruh perhitungan internal berjalan dalam satuan kanonik SI (N, m, kg, s, K). Gunakan pemilih satuan di bilah atas (SI, kN_m_C, kip_ft_F, Tonf_m_C) untuk mengonversi tampilan dan ekspor .s2k.",
    ),
]


def _match_concept(text_lower: str) -> tuple[str, str, str] | None:
    for key, keywords, en, id_text in _CONCEPT_KB:
        if _has_any(text_lower, keywords):
            return key, en, id_text
    return None


# ---------------------------------------------------------------------------
# Member targeting & model modification helpers
# ---------------------------------------------------------------------------

def _extract_designations(text: str) -> list[str]:
    out: list[str] = []
    for m in _W_DESIG_RE.finditer(text):
        out.append(f"W{m.group(1)}X{m.group(2)}".upper())
    return out


def _suggest_similar_shapes(desig: str) -> list[str]:
    m = re.match(r"W(\d+)", desig.upper())
    if m:
        prefix = f"W{m.group(1)}X"
        matches = [k for k in AISC_W_SHAPES if k.startswith(prefix)]
        if matches:
            return matches[:4]
    return list(AISC_W_SHAPES.keys())[:4]


def _frame_orientation(model: StructuralModel, frame_id: str) -> tuple[float, float, float]:
    """Return (length, abs_dz, horiz_proj) for a frame."""
    frame = next((f for f in model.frames if f.id == frame_id), None)
    if frame is None:
        return 0.0, 0.0, 0.0
    ji = next((j for j in model.joints if j.id == frame.joint_i_id), None)
    jj = next((j for j in model.joints if j.id == frame.joint_j_id), None)
    if ji is None or jj is None:
        return 0.0, 0.0, 0.0
    dx = jj.position[0] - ji.position[0]
    dy = jj.position[1] - ji.position[1]
    dz = jj.position[2] - ji.position[2]
    L = math.sqrt(dx * dx + dy * dy + dz * dz)
    return L, abs(dz), math.sqrt(dx * dx + dy * dy)


def _find_explicit_member_ids(prompt: str, model: StructuralModel) -> list[str]:
    found: list[str] = []
    for frame in model.frames:
        pat = rf"(?<![A-Za-z0-9]){re.escape(frame.id)}(?![A-Za-z0-9])"
        if re.search(pat, prompt, re.IGNORECASE):
            found.append(frame.id)
    return found


def _resolve_targets(
    prompt: str,
    model: StructuralModel,
    selected_member_id: str | None = None,
    member_spec: list[str] | str | None = None,
    default_to_all: bool = False,
) -> tuple[list[str], bool]:
    """Return (frame_ids, used_default)."""
    lower = prompt.lower()
    if isinstance(member_spec, list) and member_spec:
        id_map = {f.id.upper(): f.id for f in model.frames}
        resolved = [id_map[m.upper()] for m in member_spec if m.upper() in id_map]
        if resolved:
            return resolved, False
    elif isinstance(member_spec, str) and member_spec.strip():
        spec = member_spec.strip().lower()
        if spec in ("beams", "beam", "balok"):
            beams = [f.id for f in model.frames if (o := _frame_orientation(model, f.id))[0] > 0 and o[1] <= 0.01 * o[0]]
            if beams:
                return beams, False
        elif spec in ("columns", "column", "kolom"):
            cols = [f.id for f in model.frames if (o := _frame_orientation(model, f.id))[0] > 0 and o[2] <= 0.01 * o[0]]
            if cols:
                return cols, False
        elif spec in ("all", "semua"):
            return [f.id for f in model.frames], False

    explicit = _find_explicit_member_ids(prompt, model)
    if explicit:
        return explicit, False
    if _has_any(lower, ("beams", "beam", "balok")):
        beams = [f.id for f in model.frames if (o := _frame_orientation(model, f.id))[0] > 0 and o[1] <= 0.01 * o[0]]
        if beams:
            return beams, False
    if _has_any(lower, ("columns", "column", "kolom")):
        cols = [f.id for f in model.frames if (o := _frame_orientation(model, f.id))[0] > 0 and o[2] <= 0.01 * o[0]]
        if cols:
            return cols, False
    if _has_any(lower, ("all", "semua")):
        return [f.id for f in model.frames], False
    if _has_any(lower, ("selected", "terpilih", "this member", "ini")) and selected_member_id:
        if any(f.id == selected_member_id for f in model.frames):
            return [selected_member_id], False

    if not default_to_all and selected_member_id and any(f.id == selected_member_id for f in model.frames):
        return [selected_member_id], True
    return [f.id for f in model.frames], True


def _ensure_section_in_dict(data: dict[str, Any], designation: str, preferred_material_id: str) -> str:
    desig = designation.upper()
    for sec in data.get("frame_sections", []):
        if sec.get("kind") == "w_shape" and str(sec.get("designation", "")).upper() == desig:
            return str(sec["id"])
    existing_ids = {str(s["id"]) for s in data.get("frame_sections", [])}
    sec_id = desig
    idx = 1
    while sec_id in existing_ids:
        sec_id = f"{desig}_{idx}"
        idx += 1
    data.setdefault("frame_sections", []).append({
        "kind": "w_shape",
        "id": sec_id,
        "material_id": preferred_material_id,
        "designation": desig,
    })
    return sec_id


def _ensure_pattern_in_dict(data: dict[str, Any], pattern_id: str, name: str, ptype: str) -> str:
    for pat in data.get("load_patterns", []):
        if pat.get("id") == pattern_id:
            return pattern_id
    data.setdefault("load_patterns", []).append({
        "id": pattern_id,
        "name": name,
        "type": ptype,
        "self_weight_multiplier": 0.0,
    })
    cases = data.setdefault("load_cases", [])
    static_cases = [c for c in cases if c.get("type") == "linear_static"]
    if static_cases:
        for c in static_cases:
            c.setdefault("load_patterns", {})[pattern_id] = 1.0
    else:
        cases.append({
            "id": "LC1",
            "name": "Static",
            "type": "linear_static",
            "load_patterns": {pattern_id: 1.0},
        })
    return pattern_id


def _unique_id(items: list[dict[str, Any]], prefix: str) -> str:
    existing = {str(item.get("id", "")) for item in items}
    idx = 1
    while f"{prefix}{idx}" in existing:
        idx += 1
    return f"{prefix}{idx}"


def _apply_section_change(
    data: dict[str, Any],
    model: StructuralModel,
    targets: list[str],
    designation: str,
    lang: str,
) -> tuple[bool, str]:
    desig = designation.upper()
    if desig not in AISC_W_SHAPES:
        alts = ", ".join(_suggest_similar_shapes(desig))
        if lang == "id":
            return False, f"Profil {desig} tidak tersedia di katalog AISC. Alternatif terdekat: {alts}."
        return False, f"Section {desig} is not in the AISC catalog. Closest alternatives: {alts}."

    sec_by_id = {s["id"]: s for s in data.get("frame_sections", [])}
    default_mat = data["materials"][0]["id"] if data.get("materials") else "STEEL"
    for frame in data.get("frames", []):
        if frame["id"] in targets:
            curr_sec = sec_by_id.get(frame["section_id"], {})
            mat_id = curr_sec.get("material_id", default_mat)
            new_sec_id = _ensure_section_in_dict(data, desig, mat_id)
            frame["section_id"] = new_sec_id
            sec_by_id[new_sec_id] = next(s for s in data["frame_sections"] if s["id"] == new_sec_id)

    t_str = ", ".join(targets)
    if lang == "id":
        return True, f"Profil elemen {t_str} diubah ke {desig}."
    return True, f"Updated section of {t_str} to {desig}."


def _scale_axis(data: dict[str, Any], axis_idx: int, new_dim: float) -> float | None:
    coords = sorted({round(float(j["position"][axis_idx]), 6) for j in data.get("joints", [])})
    if len(coords) < 2:
        return None
    min_c = coords[0]
    first_spacing = next((coords[k + 1] - coords[k] for k in range(len(coords) - 1) if coords[k + 1] - coords[k] > 1e-6), None)
    if first_spacing is None or first_spacing <= 1e-6:
        return None
    factor = new_dim / first_spacing
    for j in data.get("joints", []):
        pos = list(j["position"])
        pos[axis_idx] = float(min_c + (float(pos[axis_idx]) - min_c) * factor)
        j["position"] = pos
    return factor


def _apply_modifications(
    model: StructuralModel,
    prompt: str,
    selected_member_id: str | None,
    lang: str,
    structured_mods: dict[str, Any] | None = None,
) -> tuple[StructuralModel, list[str], list[str], bool]:
    """Apply section, load, and geometry edits cleanly. Returns (new_model, tools, messages, changed)."""
    data = model.model_dump()
    tools: list[str] = []
    messages: list[str] = []
    changed = False
    lower = prompt.lower()

    # 1. Structured LLM modifications first (if valid dict provided)
    used_structured = False
    if isinstance(structured_mods, dict) and structured_mods:
        sc_list = structured_mods.get("section_changes")
        if isinstance(sc_list, list):
            for sc in sc_list:
                if not isinstance(sc, dict) or not isinstance(sc.get("designation"), str):
                    continue
                used_structured = True
                targets, _ = _resolve_targets(prompt, model, selected_member_id, member_spec=sc.get("members"))
                ok, msg = _apply_section_change(data, model, targets, sc["designation"], lang)
                messages.append(msg)
                if ok:
                    changed = True
                    if "modify_members" not in tools:
                        tools.append("modify_members")

        dist_kn = structured_mods.get("distributed_load_kn_per_m")
        if isinstance(dist_kn, (int, float)) and math.isfinite(dist_kn):
            used_structured = True
            lm = structured_mods.get("load_members")
            targets, _ = _resolve_targets(prompt, model, selected_member_id, member_spec=lm, default_to_all=True)
            if not lm:
                fl_frames = [fl["frame_id"] for fl in data.get("frame_loads", []) if fl.get("type") == "distributed"]
                if fl_frames:
                    targets = list(dict.fromkeys(fl_frames))
            val_n_m = -abs(float(dist_kn)) * 1000.0
            fls = data.setdefault("frame_loads", [])
            pat_id = _ensure_pattern_in_dict(data, "DL", "Dead", "DEAD")
            for fid in targets:
                existing = [fl for fl in fls if fl.get("frame_id") == fid and fl.get("type") == "distributed"]
                if existing:
                    for fl in existing:
                        sign = -1.0 if (not fl.get("values") or fl["values"][0] <= 0.0) else 1.0
                        fl["values"] = [sign * abs(val_n_m)]
                else:
                    fls.append({
                        "id": _unique_id(fls, "FL"),
                        "frame_id": fid,
                        "pattern_id": pat_id,
                        "type": "distributed",
                        "direction": "V3",
                        "relative_positions": [0.0, 1.0],
                        "values": [val_n_m],
                    })
            changed = True
            if "update_loads" not in tools:
                tools.append("update_loads")
            messages.append(
                f"Beban merata pada {', '.join(targets)} diubah menjadi {abs(dist_kn):.2f} kN/m."
                if lang == "id"
                else f"Updated distributed load on {', '.join(targets)} to {abs(dist_kn):.2f} kN/m."
            )

        pts = structured_mods.get("point_loads")
        if isinstance(pts, list):
            fls = data.setdefault("frame_loads", [])
            pat_id = _ensure_pattern_in_dict(data, "DL", "Dead", "DEAD")
            for pt in pts:
                if not isinstance(pt, dict) or not isinstance(pt.get("value_kn"), (int, float)):
                    continue
                used_structured = True
                fid = str(pt.get("member") or (selected_member_id or model.frames[0].id))
                if not any(f["id"] == fid for f in data.get("frames", [])):
                    continue
                rel = min(1.0, max(0.0, float(pt.get("relative_position", 0.5))))
                val_n = -abs(float(pt["value_kn"])) * 1000.0
                existing = [fl for fl in fls if fl.get("frame_id") == fid and fl.get("type") == "point"]
                if existing:
                    existing[0]["relative_positions"] = [rel]
                    existing[0]["values"] = [val_n]
                else:
                    fls.append({
                        "id": _unique_id(fls, "FL"),
                        "frame_id": fid,
                        "pattern_id": pat_id,
                        "type": "point",
                        "direction": "V3",
                        "relative_positions": [rel],
                        "values": [val_n],
                    })
                changed = True
                if "update_loads" not in tools:
                    tools.append("update_loads")
                messages.append(
                    f"Beban titik pada {fid} (xi={rel:.2f}) diatur ke {abs(pt['value_kn']):.2f} kN."
                    if lang == "id"
                    else f"Set point load on {fid} (xi={rel:.2f}) to {abs(pt['value_kn']):.2f} kN."
                )

        span_m = structured_mods.get("span_m")
        if isinstance(span_m, (int, float)) and span_m > 0.1:
            used_structured = True
            if _scale_axis(data, 0, float(span_m)) is not None:
                changed = True
                if "modify_geometry" not in tools:
                    tools.append("modify_geometry")
                messages.append(
                    f"Bentang (X) diubah menjadi {float(span_m):.2f} m."
                    if lang == "id"
                    else f"Updated span (X) to {float(span_m):.2f} m."
                )
        height_m = structured_mods.get("height_m")
        if isinstance(height_m, (int, float)) and height_m > 0.1:
            used_structured = True
            if _scale_axis(data, 2, float(height_m)) is not None:
                changed = True
                if "modify_geometry" not in tools:
                    tools.append("modify_geometry")
                messages.append(
                    f"Tinggi (Z) diubah menjadi {float(height_m):.2f} m."
                    if lang == "id"
                    else f"Updated height (Z) to {float(height_m):.2f} m."
                )

    # 2. Deterministic parsing fallback (or supplement when no structured mods given)
    if not used_structured:
        desigs = _extract_designations(prompt)
        sec_verbs = ("change", "set", "replace", "use", "swap", "make", "upsize", "ganti", "ubah", "pakai", "gunakan", "jadikan", "tukar")
        if desigs and (_has_any(lower, sec_verbs) or _find_explicit_member_ids(prompt, model) or _has_any(lower, ("beams", "beam", "balok", "columns", "column", "kolom", "all", "semua"))):
            targets, used_default = _resolve_targets(prompt, model, selected_member_id)
            ok, msg = _apply_section_change(data, model, targets, desigs[0], lang)
            if used_default and ok:
                msg += " (defaulted to selected member)" if lang == "en" else " (diterapkan ke elemen terpilih)"
            messages.append(msg)
            if ok:
                changed = True
                tools.append("modify_members")

        # Loads
        line_val = _parse_load_value(prompt, "line")
        force_val = _parse_load_value(prompt, "force")
        area_val = _parse_load_value(prompt, "area")
        pct_match = re.search(r"(\d+(?:\.\d+)?)\s*%", prompt)
        upward = _has_any(lower, ("upward", "ke atas", "+z"))

        if line_val is not None:
            explicit = _find_explicit_member_ids(prompt, model)
            if explicit or _has_any(lower, ("beams", "beam", "balok", "columns", "column", "kolom", "all", "semua")):
                targets, _ = _resolve_targets(prompt, model, selected_member_id, default_to_all=True)
            else:
                existing_dist = [fl["frame_id"] for fl in data.get("frame_loads", []) if fl.get("type") == "distributed"]
                if existing_dist:
                    targets = list(dict.fromkeys(existing_dist))
                else:
                    beams = [f.id for f in model.frames if (o := _frame_orientation(model, f.id))[0] > 0 and o[1] <= 0.01 * o[0]]
                    targets = beams or [f.id for f in model.frames]

            fls = data.setdefault("frame_loads", [])
            want_live = _has_any(lower, ("live", "hidup"))
            for fid in targets:
                existing = [fl for fl in fls if fl.get("frame_id") == fid and fl.get("type") == "distributed"]
                if existing and not want_live:
                    for fl in existing:
                        curr_v = fl["values"][0] if fl.get("values") else 0.0
                        if line_val < 0 or upward:
                            new_v = abs(line_val) if upward else line_val
                        else:
                            sign = -1.0 if curr_v <= 0.0 else 1.0
                            new_v = sign * abs(line_val)
                        fl["values"] = [float(new_v)]
                else:
                    pat_id = (
                        _ensure_pattern_in_dict(data, "LL", "Live", "LIVE")
                        if want_live
                        else (data["load_patterns"][0]["id"] if data.get("load_patterns") else _ensure_pattern_in_dict(data, "DL", "Dead", "DEAD"))
                    )
                    new_v = abs(line_val) if upward else -abs(line_val)
                    fls.append({
                        "id": _unique_id(fls, "FL"),
                        "frame_id": fid,
                        "pattern_id": pat_id,
                        "type": "distributed",
                        "direction": "V3",
                        "relative_positions": [0.0, 1.0],
                        "values": [float(new_v)],
                    })
            changed = True
            tools.append("update_loads")
            messages.append(
                f"Beban merata pada {', '.join(targets)} diubah menjadi {abs(line_val)/1000.0:.2f} kN/m."
                if lang == "id"
                else f"Updated distributed load on {', '.join(targets)} to {abs(line_val)/1000.0:.2f} kN/m."
            )

        elif pct_match and _has_any(lower, ("load", "beban")):
            pct = float(pct_match.group(1)) / 100.0
            dec = _has_any(lower, ("decrease", "reduce", "lower", "kurangi", "turunkan"))
            scale = (1.0 - pct) if dec else (1.0 + pct)
            for fl in data.get("frame_loads", []):
                if fl.get("values"):
                    fl["values"] = [float(v) * scale for v in fl["values"]]
            for jl in data.get("joint_loads", []):
                jl["values"] = [float(v) * scale for v in jl["values"]]
            for al in data.get("area_loads", []):
                al["value"] = float(al["value"]) * scale
            changed = True
            tools.append("update_loads")
            messages.append(
                f"Semua beban diskalakan dengan faktor {scale:.2f}x."
                if lang == "id"
                else f"Scaled all loads by factor {scale:.2f}x."
            )

        elif force_val is not None:
            is_lateral = _has_any(lower, ("lateral", "horizontal", "angin", "wind", "gempa", "seismic"))
            is_point = _has_any(lower, ("point load", "beban titik", "beban terpusat", "point", "tip", "ujung", "midspan", "tengah"))
            has_truss_fz = any(abs(float(jl.get("values", [0]*6)[2])) > 0.0 for jl in data.get("joint_loads", []))
            if is_lateral:
                pat_id = _ensure_pattern_in_dict(data, "WL", "Wind", "WIND")
                joints = data.get("joints", [])
                max_z = max((float(j["position"][2]) for j in joints), default=0.0)
                roof = [j for j in joints if not j.get("restraint_id") and abs(float(j["position"][2]) - max_z) < 1e-4]
                if not roof:
                    roof = [j for j in joints if abs(float(j["position"][2]) - max_z) < 1e-4]
                axis = 1 if _has_any(lower, ("arah y", "in y", "y direction", "y-direction")) else 0
                per_j = float(force_val) / max(1, len(roof))
                jls = data.setdefault("joint_loads", [])
                for j in roof:
                    vals = [0.0] * 6
                    vals[axis] = per_j
                    jls.append({
                        "id": _unique_id(jls, "JL"),
                        "joint_id": j["id"],
                        "pattern_id": pat_id,
                        "values": vals,
                    })
                changed = True
                tools.append("update_loads")
                axis_lbl = "FY" if axis == 1 else "FX"
                messages.append(
                    f"Beban lateral {abs(force_val)/1000.0:.2f} kN ({axis_lbl}, pola WL) dibagi rata ke {len(roof)} titik atap."
                    if lang == "id"
                    else f"Applied lateral load {abs(force_val)/1000.0:.2f} kN ({axis_lbl}, pattern WL) across {len(roof)} roof joints."
                )
            elif has_truss_fz and not is_point:
                max_fz = max(abs(float(jl["values"][2])) for jl in data["joint_loads"])
                scale = abs(force_val) / max_fz if max_fz > 1e-12 else 1.0
                for jl in data["joint_loads"]:
                    vals = list(jl["values"])
                    vals[2] = float(vals[2]) * scale
                    jl["values"] = vals
                changed = True
                tools.append("update_loads")
                messages.append(
                    f"Beban nodal rangka batang diskalakan ke maksimum {abs(force_val)/1000.0:.2f} kN."
                    if lang == "id"
                    else f"Scaled truss joint loads to max {abs(force_val)/1000.0:.2f} kN."
                )
            else:
                targets, _ = _resolve_targets(prompt, model, selected_member_id)
                fid = targets[0]
                L, _, _ = _frame_orientation(model, fid)
                rel = 0.5
                if _has_any(lower, ("tip", "ujung", "end")):
                    rel = 1.0
                elif _has_any(lower, ("midspan", "tengah")):
                    rel = 0.5
                else:
                    m_pos = re.search(r"(?:at|di|pada)\s*(\d+(?:\.\d+)?)\s*m\b", prompt, re.IGNORECASE)
                    if m_pos and L > 0:
                        rel = min(1.0, max(0.0, float(m_pos.group(1)) / L))
                fls = data.setdefault("frame_loads", [])
                pat_id = data["load_patterns"][0]["id"] if data.get("load_patterns") else _ensure_pattern_in_dict(data, "DL", "Dead", "DEAD")
                val_n = abs(force_val) if upward else -abs(force_val)
                existing = [fl for fl in fls if fl.get("frame_id") == fid and fl.get("type") == "point"]
                if existing:
                    existing[0]["relative_positions"] = [rel]
                    existing[0]["values"] = [float(val_n)]
                else:
                    fls.append({
                        "id": _unique_id(fls, "FL"),
                        "frame_id": fid,
                        "pattern_id": pat_id,
                        "type": "point",
                        "direction": "V3",
                        "relative_positions": [rel],
                        "values": [float(val_n)],
                    })
                changed = True
                tools.append("update_loads")
                messages.append(
                    f"Beban titik pada {fid} (xi={rel:.2f}) diatur ke {abs(force_val)/1000.0:.2f} kN."
                    if lang == "id"
                    else f"Set point load on {fid} (xi={rel:.2f}) to {abs(force_val)/1000.0:.2f} kN."
                )

        if area_val is not None and data.get("areas"):
            als = data.setdefault("area_loads", [])
            pat_id = data["load_patterns"][0]["id"] if data.get("load_patterns") else _ensure_pattern_in_dict(data, "DL", "Dead", "DEAD")
            val_pa = abs(area_val) if upward else -abs(area_val)
            for area in data["areas"]:
                existing = [al for al in als if al.get("area_id") == area["id"]]
                if existing:
                    for al in existing:
                        al["value"] = float(val_pa)
                else:
                    als.append({
                        "id": _unique_id(als, "AL"),
                        "area_id": area["id"],
                        "pattern_id": pat_id,
                        "type": "uniform",
                        "direction": "FZ",
                        "value": float(val_pa),
                    })
            changed = True
            if "update_loads" not in tools:
                tools.append("update_loads")
            messages.append(
                f"Beban pelat/area diubah menjadi {abs(area_val)/1000.0:.2f} kN/m²."
                if lang == "id"
                else f"Updated area loads to {abs(area_val)/1000.0:.2f} kN/m²."
            )

        # Geometry edits
        p = _parse_dimensions_and_counts(prompt)
        geom_verbs = ("change", "set", "make", "ubah", "ganti", "jadikan", "jadi", "menjadi", "increase", "perbesar", "to")
        if _has_any(lower, geom_verbs):
            if _has_any(lower, ("span", "bentang")) and p["span"] is not None:
                if _scale_axis(data, 0, float(p["span"])) is not None:
                    changed = True
                    tools.append("modify_geometry")
                    messages.append(
                        f"Bentang (X) diubah menjadi {float(p['span']):.2f} m."
                        if lang == "id"
                        else f"Updated span (X) to {float(p['span']):.2f} m."
                    )
            if _has_any(lower, ("length", "panjang")) and p["length"] is not None and not _has_any(lower, ("span", "bentang")):
                if _scale_axis(data, 0, float(p["length"])) is not None:
                    changed = True
                    if "modify_geometry" not in tools:
                        tools.append("modify_geometry")
                    messages.append(
                        f"Panjang (X) diubah menjadi {float(p['length']):.2f} m."
                        if lang == "id"
                        else f"Updated length (X) to {float(p['length']):.2f} m."
                    )
            if _has_any(lower, ("height", "tinggi", "tall")) and p["height"] is not None:
                if _scale_axis(data, 2, float(p["height"])) is not None:
                    changed = True
                    if "modify_geometry" not in tools:
                        tools.append("modify_geometry")
                    messages.append(
                        f"Tinggi (Z) diubah menjadi {float(p['height']):.2f} m."
                        if lang == "id"
                        else f"Updated height (Z) to {float(p['height']):.2f} m."
                    )
            if _has_any(lower, ("width", "lebar")) and p["width"] is not None:
                y_vals = {round(float(j["position"][1]), 6) for j in data.get("joints", [])}
                axis = 1 if len(y_vals) > 1 else 0
                if _scale_axis(data, axis, float(p["width"])) is not None:
                    changed = True
                    if "modify_geometry" not in tools:
                        tools.append("modify_geometry")
                    lbl = "Y" if axis == 1 else "X"
                    messages.append(
                        f"Lebar ({lbl}) diubah menjadi {float(p['width']):.2f} m."
                        if lang == "id"
                        else f"Updated width ({lbl}) to {float(p['width']):.2f} m."
                    )

    if not changed:
        return model, tools, messages, False

    try:
        updated = StructuralModel.model_validate(data)
        return updated, tools, messages, True
    except ValidationError as exc:
        err = f"Model update rejected by schema validation: {exc}" if lang == "en" else f"Perubahan ditolak oleh validasi skema: {exc}"
        return model, [], [err], False


# ---------------------------------------------------------------------------
# External LLM integration (multi-turn + structured modifications)
# ---------------------------------------------------------------------------

def _normalize_history(history: list[AgentMessage] | None, limit: int = 10) -> list[dict[str, str]]:
    if not history:
        return []
    cleaned: list[dict[str, str]] = []
    for msg in history:
        role = msg.role.strip().lower()
        if role not in ("user", "assistant"):
            continue
        content = msg.content.strip()
        if not content:
            continue
        content = content[:2000]
        if cleaned and cleaned[-1]["role"] == role:
            cleaned[-1]["content"] = (cleaned[-1]["content"] + "\n" + content)[:2000]
        else:
            cleaned.append({"role": role, "content": content})
    cleaned = cleaned[-limit:]
    while cleaned and cleaned[0]["role"] == "assistant":
        cleaned.pop(0)
    return cleaned


def _build_context_summary(model: StructuralModel | None, selected_member_id: str | None) -> str:
    if model is None:
        return "No model loaded yet."
    sec_by_id = {s.id: getattr(s, "designation", s.id) for s in model.frame_sections}
    frame_pairs = [f"{f.id}:{sec_by_id.get(f.section_id, f.section_id)}" for f in model.frames[:40]]
    more = f" (+{len(model.frames) - 40} more)" if len(model.frames) > 40 else ""
    load_bits: list[str] = []
    if model.frame_loads:
        load_bits.append(f"{len(model.frame_loads)} frame loads")
    if model.joint_loads:
        load_bits.append(f"{len(model.joint_loads)} joint loads")
    if model.area_loads:
        load_bits.append(f"{len(model.area_loads)} area loads")
    return (
        f"Active model '{model.name}' ({len(model.joints)} joints, {len(model.frames)} frames, {len(model.areas)} areas). "
        f"Frames: {', '.join(frame_pairs)}{more}. "
        f"Loads: {', '.join(load_bits) if load_bits else 'none'}. "
        f"Selected member: {selected_member_id or 'none'}."
    )


def _call_external_llm(
    config: LLMConfig,
    prompt: str,
    context_summary: str,
    history: list[AgentMessage] | None = None,
) -> dict[str, Any] | None:
    system_prompt = (
        "You are a structural engineering AI planner for SAP Cloud (English & Indonesian). "
        "Return strict JSON with keys: "
        "`actions` (list from ['create_model', 'modify_model', 'update_loads', 'run_analysis', "
        "'run_modal', 'run_p_delta', 'run_steel_design', 'optimize_sections', 'query_forces', 'general_qa']), "
        "`explanation` (string), "
        "`answer` (optional string for general_qa), "
        "`model_spec` (optional StructuralModel JSON in SI units — include ONLY when user asks to create a new structure), "
        "`modifications` (optional object: {section_changes:[{members:[ids]|'beams'|'columns'|'all', designation}], "
        "distributed_load_kn_per_m, load_members, point_loads:[{member, value_kn, relative_position}], span_m, height_m}). "
        "Keep the existing model unless asked to replace it. "
        "NEVER fabricate numerical structural forces, displacements, frequencies, or D/C ratios; leave all numbers to solver tools."
    )
    user_content = f"Request: {prompt}\nContext: {context_summary}"
    hist = _normalize_history(history)

    try:
        with httpx.Client(timeout=20.0) as client:
            if config.provider in ("openai", "openrouter"):
                messages = [{"role": "system", "content": system_prompt}]
                messages.extend(hist)
                messages.append({"role": "user", "content": user_content})
                resp = client.post(
                    config.base_url,
                    headers={"Authorization": f"Bearer {config.api_key}", "Content-Type": "application/json"},
                    json={
                        "model": config.model,
                        "response_format": {"type": "json_object"},
                        "messages": messages,
                    },
                )
                resp.raise_for_status()
                raw = resp.json()["choices"][0]["message"]["content"]
                return json.loads(raw)

            if config.provider == "gemini":
                url = f"{config.base_url.rstrip('/')}/{config.model}:generateContent?key={config.api_key}"
                contents = [
                    {
                        "role": "model" if m["role"] == "assistant" else "user",
                        "parts": [{"text": m["content"]}],
                    }
                    for m in hist
                ]
                contents.append({"role": "user", "parts": [{"text": user_content}]})
                resp = client.post(
                    url,
                    json={
                        "systemInstruction": {"parts": [{"text": system_prompt}]},
                        "contents": contents,
                        "generationConfig": {"responseMimeType": "application/json"},
                    },
                )
                resp.raise_for_status()
                raw = resp.json()["candidates"][0]["content"]["parts"][0]["text"]
                return json.loads(raw)

            if config.provider == "anthropic":
                messages = list(hist)
                messages.append({"role": "user", "content": user_content})
                resp = client.post(
                    config.base_url,
                    headers={
                        "x-api-key": config.api_key,
                        "anthropic-version": "2023-06-01",
                        "Content-Type": "application/json",
                    },
                    json={
                        "model": config.model,
                        "max_tokens": 1500,
                        "system": system_prompt,
                        "messages": messages,
                    },
                )
                resp.raise_for_status()
                raw = resp.json()["content"][0]["text"]
                return json.loads(raw)
    except Exception:
        return None
    return None


# ---------------------------------------------------------------------------
# Intent classification (deterministic)
# ---------------------------------------------------------------------------

_CREATE_VERBS = (
    "create", "generate", "build", "buat", "buatkan", "bikin", "rancang",
    "new model", "model baru", "make a", "make an", "make new", "design a", "design an", "design new",
)
_STRUCT_NOUNS = (
    "frame", "portal", "beam", "cantilever", "truss", "building", "structure",
    "story", "storey", "floor", "bay", "column",
    "rangka", "balok", "kantilever", "kuda-kuda", "kuda kuda", "gedung",
    "bangunan", "struktur", "lantai", "tingkat", "kolom",
)
_GREETING_TOKENS = ("hi", "hello", "halo", "hai", "help", "bantuan", "what can you do", "apa yang bisa")
_QA_TRIGGERS = (
    "apa itu", "apa yang dimaksud", "maksudnya", "artinya",
    "what is a", "what is an", "what is", "what's a", "what's an", "what's",
    "what does", "meaning of", "define", "definition",
    "explain", "jelaskan", "terangkan", "how does", "bagaimana", "why", "kenapa", "mengapa",
)
_DATA_FORCE = ("force", "forces", "moment", "shear", "axial", "reaction", "gaya", "momen", "geser", "aksial", "reaksi")
_DATA_DISP = ("displacement", "deflection", "lendutan", "perpindahan", "simpangan", "drift")
_DATA_MODAL = ("modal", "mode", "modes", "frequency", "frekuensi", "period", "periode")
_DATA_PDELTA = ("p-delta", "p delta", "pdelta", "second-order", "orde kedua")
_DATA_DESIGN = ("steel", "aisc", "design", "check", "cek", "periksa", "desain", "baja", "d/c", "aman", "safe", "capacity", "kapasitas")
_DATA_OPTIM = ("optim", "optimize", "optimise", "upsize", "resize", "perbesar", "optimasi", "recommend")
_DATA_ANALYZE = ("analyze", "analyse", "analysis", "solve", "run", "hitung", "analisis", "analisa", "jalankan", "calculate")


def _classify_deterministic(prompt: str, model: StructuralModel | None) -> str:
    lower = prompt.lower().strip()
    if "s2k" in lower and "table:" in lower:
        return "import_s2k"

    word_count = len(re.findall(r"\S+", lower))
    if word_count <= 8 and _has_any(lower, _GREETING_TOKENS):
        return "greeting"

    has_strong_create = _has_any(lower, _CREATE_VERBS)
    has_struct_noun = _has_any(lower, _STRUCT_NOUNS)
    is_question = "?" in prompt or _has_any(lower, _QA_TRIGGERS)

    # Create detection
    if has_strong_create and has_struct_noun:
        return "create"
    if model is None and has_struct_noun and not is_question:
        if re.search(r"\d", prompt):
            return "create"

    # Modify detection when model exists
    if model is not None:
        desigs = _extract_designations(prompt)
        sec_verbs = ("change", "set", "replace", "use", "swap", "make", "upsize", "ganti", "ubah", "pakai", "gunakan", "jadikan", "tukar")
        if desigs and (
            _has_any(lower, sec_verbs)
            or _find_explicit_member_ids(prompt, model)
            or _has_any(lower, ("beams", "beam", "balok", "columns", "column", "kolom", "all", "semua"))
        ):
            return "modify"

        has_load_val = any(_parse_load_value(prompt, k) is not None for k in ("line", "force", "area"))
        has_pct_load = bool(re.search(r"\d+\s*%", prompt)) and _has_any(lower, ("load", "beban"))
        if (_has_any(lower, ("load", "beban")) and has_load_val) or has_pct_load:
            return "modify"
        if has_load_val and _has_any(lower, ("change", "set", "ubah", "ganti", "jadi", "menjadi", "add", "tambah", "apply")):
            return "modify"

        geom_verbs = ("change", "set", "make", "ubah", "ganti", "jadikan", "jadi", "menjadi", "increase", "perbesar")
        geom_nouns = ("span", "bentang", "height", "tinggi", "tall", "length", "panjang", "width", "lebar")
        if _has_any(lower, geom_nouns) and _has_any(lower, geom_verbs) and re.search(r"\d", prompt):
            return "modify"

    # Failure explanation
    if _has_any(lower, ("why", "kenapa", "mengapa")) and _has_any(
        lower, ("fail", "failed", "gagal", "tidak aman", "not pass", "overstress", "melebihi")
    ):
        return "explain_failure"

    # Concept Q&A
    if _has_any(lower, _QA_TRIGGERS) and _match_concept(lower) is not None:
        return "general_qa"

    # Data / solver queries
    if model is not None:
        if any(
            _has_any(lower, grp)
            for grp in (_DATA_FORCE, _DATA_DISP, _DATA_MODAL, _DATA_PDELTA, _DATA_DESIGN, _DATA_OPTIM, _DATA_ANALYZE)
        ) or any(w in lower for w in ("analy", "optim")):
            return "query_data"

        if _has_any(lower, ("status", "summary", "ringkasan", "info model", "describe model", "deskripsikan model")):
            return "status"

    return "unknown"


def _describe_model_line(model: StructuralModel, meta: dict[str, Any] | None, lang: str) -> str:
    if meta:
        tpl = meta.get("template")
        if tpl == "portal":
            return (
                f"Model dibuat: portal baja {meta['span_m']:.2f} m x {meta['height_m']:.2f} m "
                f"({len(model.joints)} titik, {len(model.frames)} elemen W12X40, beban merata {meta['w_n_m']/1000.0:.2f} kN/m)."
                if lang == "id"
                else f"Created steel portal frame {meta['span_m']:.2f} m x {meta['height_m']:.2f} m "
                f"({len(model.joints)} joints, {len(model.frames)} W12X40 frames, UDL {meta['w_n_m']/1000.0:.2f} kN/m)."
            )
        if tpl == "multi_story":
            return (
                f"Model dibuat: portal baja {meta['stories']} lantai x {meta['bays']} bentang "
                f"(bentang {meta['bay_w_m']:.2f} m, tinggi lantai {meta['story_h_m']:.2f} m, "
                f"{len(model.joints)} titik, {len(model.frames)} elemen, beban {meta['w_n_m']/1000.0:.2f} kN/m)."
                if lang == "id"
                else f"Created {meta['stories']}-story, {meta['bays']}-bay steel frame "
                f"({meta['bay_w_m']:.2f} m bays, {meta['story_h_m']:.2f} m story height, "
                f"{len(model.joints)} joints, {len(model.frames)} frames, UDL {meta['w_n_m']/1000.0:.2f} kN/m)."
            )
        if tpl == "cantilever":
            lt = (
                f"beban titik {meta['load_si']/1000.0:.2f} kN di ujung"
                if meta["is_point"]
                else f"beban merata {meta['load_si']/1000.0:.2f} kN/m"
            ) if lang == "id" else (
                f"{meta['load_si']/1000.0:.2f} kN tip point load"
                if meta["is_point"]
                else f"{meta['load_si']/1000.0:.2f} kN/m UDL"
            )
            return (
                f"Model dibuat: balok kantilever {meta['length_m']:.2f} m (W12X40, {lt})."
                if lang == "id"
                else f"Created {meta['length_m']:.2f} m cantilever beam (W12X40, {lt})."
            )
        if tpl in ("truss_2d", "truss_3d"):
            dim = "3D" if tpl == "truss_3d" else "2D"
            return (
                f"Model dibuat: rangka batang Pratt {dim} {meta['span_m']:.2f} m ({meta['panels']} panel, {len(model.joints)} titik, {len(model.frames)} batang W8X31)."
                if lang == "id"
                else f"Created {dim} Pratt truss {meta['span_m']:.2f} m ({meta['panels']} panels, {len(model.joints)} joints, {len(model.frames)} W8X31 members)."
            )

    return (
        f"Model aktif: '{model.name}' ({len(model.joints)} titik, {len(model.frames)} elemen, {len(model.areas)} area)."
        if lang == "id"
        else f"Active model: '{model.name}' ({len(model.joints)} joints, {len(model.frames)} frames, {len(model.areas)} areas)."
    )


def _greeting_message(model: StructuralModel | None, lang: str) -> str:
    if lang == "id":
        base = (
            "Halo! Saya asisten rekayasa struktur SAP Cloud. Hal yang dapat saya bantu:\n"
            "- Membuat model: portal 1 lantai, gedung multi-lantai, kantilever, atau rangka batang 2D/3D\n"
            "- Mengubah model aktif: mis. \"ganti B1 ke W14X68\", \"ubah beban jadi 25 kN/m\", \"ubah bentang jadi 8 m\"\n"
            "- Menjalankan analisis & desain: statik 6-DOF, modal, P-Delta, cek baja AISC 360 & optimasi profil\n"
            "- Menjawab pertanyaan konsep: mis. \"apa itu D/C ratio?\", \"jelaskan mode 1\", \"kenapa B1 gagal?\""
        )
        if model:
            base += f"\nModel aktif saat ini: '{model.name}' ({len(model.joints)} titik, {len(model.frames)} elemen)."
        return base
    base = (
        "Hello! I am the SAP Cloud structural engineering assistant. I can help you:\n"
        "- Create models: portal frames, multi-story/multi-bay frames, cantilevers, and 2D/3D trusses\n"
        "- Modify the active model: e.g. \"change C1 to W14X90\", \"set load to 25 kN/m\", \"change span to 8 m\"\n"
        "- Run verified solver checks: 6-DOF static, modal, P-Delta, AISC 360 steel checks & section optimization\n"
        "- Answer concept questions: e.g. \"what is D/C ratio?\", \"explain mode 1\", \"why did B1 fail?\""
    )
    if model:
        base += f"\nActive model: '{model.name}' ({len(model.joints)} joints, {len(model.frames)} frames)."
    return base


def _fallback_help(model: StructuralModel | None, lang: str) -> str:
    if lang == "id":
        if model is None:
            return (
                "Belum ada model aktif. Coba salah satu perintah berikut:\n"
                "- \"Buat portal baja 6 m x 3,5 m\"\n"
                "- \"Buat portal 3 lantai 2 bay\"\n"
                "- \"Apa itu D/C ratio?\""
            )
        return (
            f"Saya belum memahami perintah itu secara spesifik untuk model '{model.name}'. Coba:\n"
            "- \"Ganti B1 ke W14X68\"\n"
            "- \"Ubah beban jadi 25 kN/m\"\n"
            "- \"Jelaskan mode 1\" atau \"Berapa gaya dalam B1?\""
        )
    if model is None:
        return (
            "No model is loaded yet. Try one of these prompts:\n"
            "- \"Create a 6 m by 3.5 m steel portal frame\"\n"
            "- \"Create a 2 story 3 bay frame\"\n"
            "- \"What is D/C ratio?\""
        )
    return (
        f"I didn't match a specific action for '{model.name}'. Try:\n"
        "- \"Change C1 to W14X90\"\n"
        "- \"Set load to 25 kN/m\"\n"
        "- \"Explain mode 1\" or \"What are the member forces?\""
    )


def _dominant_mode_direction(mode_shape_by_joint: dict[str, list[float]]) -> str:
    sx = sum(v[0] * v[0] for v in mode_shape_by_joint.values())
    sy = sum(v[1] * v[1] for v in mode_shape_by_joint.values())
    sz = sum(v[2] * v[2] for v in mode_shape_by_joint.values())
    if sx >= sy and sx >= sz:
        return "X"
    if sy >= sx and sy >= sz:
        return "Y"
    return "Z"


# ---------------------------------------------------------------------------
# Main entry point
# ---------------------------------------------------------------------------

def run_agent(
    prompt: str,
    context_model: StructuralModel | None = None,
    selected_member_id: str | None = None,
    history: list[AgentMessage] | None = None,
) -> AgentResponse:
    lang = _detect_lang(prompt, history)
    normalized = prompt.lower()
    tools: list[str] = []
    citations = ["Deterministic schema validation", "Solver-in-the-loop results only"]
    model = context_model
    provider_used = "deterministic"
    created_meta: dict[str, Any] | None = None

    llm_cfg = resolve_llm_config()
    llm_plan: dict[str, Any] | None = None
    if llm_cfg is not None:
        ctx = _build_context_summary(model, selected_member_id)
        llm_plan = _call_external_llm(llm_cfg, prompt, ctx, history=history)
        if isinstance(llm_plan, dict):
            provider_used = f"{llm_cfg.provider}:{llm_cfg.model}"

    llm_actions = set(llm_plan.get("actions", [])) if isinstance(llm_plan, dict) and isinstance(llm_plan.get("actions"), list) else set()

    det_intent = _classify_deterministic(prompt, model)
    followup_members: list[str] = []
    followup_desig: str | None = None

    # Follow-up intent inheritance when current message didn't match anything specific
    if det_intent == "unknown" and not llm_actions and history:
        prev_user = next((m.content for m in reversed(history) if m.role == "user"), None)
        if prev_user:
            prev_intent = _classify_deterministic(prev_user, model)
            if prev_intent == "query_data":
                det_intent = "query_data"
                normalized = prev_user.lower() + " " + normalized
                if model:
                    followup_members = _find_explicit_member_ids(prompt, model)
            elif prev_intent == "modify" and model:
                prev_desigs = _extract_designations(prev_user)
                cur_members = _find_explicit_member_ids(prompt, model)
                if prev_desigs and cur_members:
                    det_intent = "modify"
                    followup_desig = prev_desigs[0]
                    followup_members = cur_members

    # Determine effective intent
    intent = det_intent
    if llm_actions:
        if "create_model" in llm_actions:
            intent = "create"
        elif llm_actions & {"modify_model", "update_loads"}:
            intent = "modify"
        elif "general_qa" in llm_actions and not (llm_actions & {"run_analysis", "run_modal", "run_p_delta", "run_steel_design", "optimize_sections", "query_forces"}):
            intent = "general_qa"
        elif det_intent == "unknown" and (llm_actions & {"run_analysis", "run_modal", "run_p_delta", "run_steel_design", "optimize_sections", "query_forces"}):
            intent = "query_data"

    # Handle S2K import
    if intent == "import_s2k":
        model = parse_s2k(prompt)
        tools.append("import_s2k")
        issues = validate_structural_sanity(model)
        if issues:
            return AgentResponse(
                message="The structural model failed deterministic sanity checks: " + "; ".join(issues),
                model=model,
                tools_invoked=tools,
                citations=citations + ["Internal structural sanity checks"],
                provider_used=provider_used,
                intent="import_s2k",
            )
        return AgentResponse(
            message=_describe_model_line(model, None, lang),
            model=model,
            tools_invoked=tools,
            citations=citations,
            provider_used=provider_used,
            intent="import_s2k",
        )

    # Handle greeting / help without touching the active model
    if intent == "greeting" and not llm_actions:
        return AgentResponse(
            message=_greeting_message(model, lang),
            model=model,
            tools_invoked=[],
            citations=citations,
            provider_used=provider_used,
            intent="greeting",
        )

    # Handle model creation (only when explicitly requested or LLM create_model)
    parts: list[str] = []
    if llm_plan and isinstance(llm_plan.get("explanation"), str) and llm_plan["explanation"].strip():
        if intent != "general_qa":
            parts.append(llm_plan["explanation"].strip())

    if intent == "create":
        spec = llm_plan.get("model_spec") if isinstance(llm_plan, dict) else None
        applied_spec = False
        if isinstance(spec, dict):
            try:
                model = StructuralModel.model_validate(spec)
                tools.append("create_model_from_spec")
                applied_spec = True
            except Exception:
                pass
        if not applied_spec:
            model, created_meta = build_model_from_prompt(prompt)
            tools.append("create_model_from_spec")
        if not parts:
            parts.append(_describe_model_line(model, created_meta, lang))

    # Handle model modification (preserves active model!)
    mod_messages: list[str] = []
    if intent == "modify" and model is not None:
        if followup_desig and followup_members:
            data = model.model_dump()
            ok, msg = _apply_section_change(data, model, followup_members, followup_desig, lang)
            mod_messages.append(msg)
            if ok:
                try:
                    model = StructuralModel.model_validate(data)
                    tools.append("modify_members")
                except ValidationError as exc:
                    mod_messages = [str(exc)]
        else:
            smods = llm_plan.get("modifications") if isinstance(llm_plan, dict) else None
            model, mod_tools, mod_messages, _ = _apply_modifications(
                model, prompt, selected_member_id, lang, structured_mods=smods
            )
            tools.extend(mod_tools)
        parts.extend(mod_messages)

    # Sanity check if we have a model that was created or modified
    if model is not None and any(t in tools for t in ("create_model_from_spec", "modify_members", "update_loads", "modify_geometry")):
        issues = validate_structural_sanity(model)
        if issues:
            return AgentResponse(
                message="The structural model failed deterministic sanity checks: " + "; ".join(issues),
                model=model,
                tools_invoked=tools,
                citations=citations + ["Internal structural sanity checks"],
                provider_used=provider_used,
                intent=intent,
            )

    # Determine which solver actions are needed
    want_forces = _has_any(normalized, _DATA_FORCE) or "query_forces" in llm_actions
    want_disp = _has_any(normalized, _DATA_DISP)
    want_modal = _has_any(normalized, _DATA_MODAL) or "run_modal" in llm_actions
    want_pdelta = _has_any(normalized, _DATA_PDELTA) or "run_p_delta" in llm_actions
    want_optim = _has_any(normalized, _DATA_OPTIM) or "optimize_sections" in llm_actions or "optim" in normalized
    want_design = _has_any(normalized, _DATA_DESIGN) or want_optim or "run_steel_design" in llm_actions
    want_analyze = (
        _has_any(normalized, _DATA_ANALYZE)
        or "analy" in normalized
        or "run_analysis" in llm_actions
        or want_forces
        or want_disp
        or want_modal
        or want_design
    )

    # Handle status / summary without running solver
    if intent == "status" and model is not None and not llm_actions:
        if not parts:
            parts.append(_describe_model_line(model, None, lang))
        return AgentResponse(
            message="\n".join(parts),
            model=model,
            tools_invoked=[],
            citations=citations,
            provider_used=provider_used,
            intent="status",
        )

    # Handle unknown fallback (never return boilerplate solver string)
    if intent == "unknown" and not llm_actions:
        return AgentResponse(
            message=_fallback_help(model, lang),
            model=model,
            tools_invoked=[],
            citations=citations,
            provider_used=provider_used,
            intent="unknown",
        )

    analysis_summary: dict[str, Any] | None = None
    design_checks: list[dict[str, Any]] = []

    # Handle concept Q&A
    if intent == "general_qa":
        tools.append("general_qa")
        if llm_plan and isinstance(llm_plan.get("answer"), str) and llm_plan["answer"].strip():
            parts = [llm_plan["answer"].strip()]
        elif llm_plan and isinstance(llm_plan.get("explanation"), str) and llm_plan["explanation"].strip():
            parts = [llm_plan["explanation"].strip()]
        else:
            concept = _match_concept(normalized)
            if concept is not None:
                ckey, en_text, id_text = concept
                parts.append(id_text if lang == "id" else en_text)
                if model is None:
                    parts.append("Belum ada model aktif saat ini." if lang == "id" else "No active model is currently loaded.")
                elif ckey == "dc_ratio":
                    detail = linear_static_detailed(model)
                    demands = design_demands(detail.member_stations)
                    tools.append("run_analysis")
                    tools.append("run_steel_design")
                    for frame in model.frames:
                        sec = next((s for s in model.frame_sections if s.id == frame.section_id), None)
                        desig = getattr(sec, "designation", None)
                        if desig and desig.upper() in AISC_W_SHAPES:
                            d = demands[frame.id]
                            chk = check_steel_member(frame.id, d["axial"], d["moment"], designation=desig)
                            design_checks.append(chk.model_dump())
                    if design_checks:
                        gov = max(design_checks, key=lambda c: c["ratio"])
                        parts.append(
                            f"Pada model aktif '{model.name}', elemen penentu adalah {gov['member_id']} dengan D/C = {gov['ratio']:.2f} ({gov['status']})."
                            if lang == "id"
                            else f"In '{model.name}', the governing member is {gov['member_id']} with D/C = {gov['ratio']:.2f} ({gov['status']})."
                        )
                    analysis_summary = {
                        "max_displacement_m": detail.max_displacement_m,
                        "max_displacement_joint": detail.max_displacement_joint,
                        "fundamental_frequency_hz": 0.0,
                        "fundamental_period_s": 0.0,
                        "member_forces": detail.member_forces,
                        "displacements": detail.displacements,
                        "reactions": detail.reactions,
                        "member_stations": detail.member_stations,
                        "load_case_id": detail.load_case_id,
                    }
                elif ckey == "modal":
                    mres = modal_analysis_detailed(model, max_modes=6)
                    tools.append("run_modal")
                    freqs = mres["frequencies"]
                    pers = mres["periods"]
                    parts_r = mres["participation_ratios"]
                    shapes = mres["mode_shapes"]
                    if freqs:
                        mode_match = re.search(r"mode\s*(\d+)", normalized)
                        m_idx = (int(mode_match.group(1)) - 1) if mode_match else 0
                        m_idx = max(0, min(m_idx, len(freqs) - 1))
                        dom = _dominant_mode_direction(shapes[m_idx]) if m_idx < len(shapes) else "X"
                        parts.append(
                            f"Mode {m_idx + 1} pada '{model.name}': f = {_fmt_hz(freqs[m_idx])}, T = {_fmt_s(pers[m_idx])}, partisipasi massa X = {parts_r[m_idx]:.1f}%, arah dominan {dom}."
                            if lang == "id"
                            else f"Mode {m_idx + 1} of '{model.name}': f = {_fmt_hz(freqs[m_idx])}, T = {_fmt_s(pers[m_idx])}, X mass participation = {parts_r[m_idx]:.1f}%, dominant direction {dom}."
                        )
                        detail = linear_static_detailed(model)
                        analysis_summary = {
                            "max_displacement_m": detail.max_displacement_m,
                            "max_displacement_joint": detail.max_displacement_joint,
                            "fundamental_frequency_hz": freqs[0],
                            "fundamental_period_s": pers[0],
                            "member_forces": detail.member_forces,
                            "displacements": detail.displacements,
                            "reactions": detail.reactions,
                            "member_stations": detail.member_stations,
                            "load_case_id": detail.load_case_id,
                            "modal": mres,
                        }
                elif ckey == "p_delta":
                    pd = p_delta(model)
                    tools.append("run_p_delta")
                    parts.append(
                        f"Pada '{model.name}': konvergen = {'Ya' if pd.converged else 'Tidak'} ({pd.iterations} iterasi), amplifikasi = {pd.amplification:.3f}x, perpindahan maks = {_fmt_mm(pd.roof_displacement)}."
                        if lang == "id"
                        else f"For '{model.name}': converged = {'Yes' if pd.converged else 'No'} ({pd.iterations} iterations), amplification = {pd.amplification:.3f}x, max displacement = {_fmt_mm(pd.roof_displacement)}."
                    )
                elif ckey == "deflection":
                    detail = linear_static_detailed(model)
                    tools.append("run_analysis")
                    parts.append(
                        f"Perpindahan maksimum pada '{model.name}' saat ini adalah {_fmt_mm(detail.max_displacement_m)} di {detail.max_displacement_joint}."
                        if lang == "id"
                        else f"Current max displacement in '{model.name}' is {_fmt_mm(detail.max_displacement_m)} at {detail.max_displacement_joint}."
                    )
                else:
                    parts.append(_describe_model_line(model, None, lang))
            else:
                parts.append(_fallback_help(model, lang))

        return AgentResponse(
            message="\n".join(parts),
            model=model,
            tools_invoked=list(dict.fromkeys(tools)),
            citations=citations,
            analysis_summary=analysis_summary,
            design_checks=design_checks,
            provider_used=provider_used,
            intent="general_qa",
        )

    # Handle failure explanation
    if intent == "explain_failure" and model is not None:
        detail = linear_static_detailed(model)
        demands = design_demands(detail.member_stations)
        mres = modal_analysis_detailed(model, max_modes=6)
        tools.extend(["run_analysis", "run_steel_design", "explain_results"])
        citations.append("6-DOF Direct Stiffness Solver & Generalized Eigenvalue Modal Analysis")
        citations.append("AISC 360 Steel Interaction Check")

        targets, _ = _resolve_targets(prompt, model, selected_member_id)
        all_checks_map: dict[str, dict[str, Any]] = {}
        for frame in model.frames:
            sec = next((s for s in model.frame_sections if s.id == frame.section_id), None)
            desig = getattr(sec, "designation", None)
            if desig and desig.upper() in AISC_W_SHAPES:
                d = demands[frame.id]
                chk = check_steel_member(frame.id, d["axial"], d["moment"], designation=desig).model_dump()
                chk["designation"] = desig.upper()
                design_checks.append(chk)
                all_checks_map[frame.id] = chk

        for tid in targets:
            chk = all_checks_map.get(tid)
            if not chk:
                continue
            desig = chk["designation"]
            sec_props = AISC_W_SHAPES[desig]
            p_cap = sec_props["area"] * 345.0e6
            m_cap = 345.0e6 * sec_props["ix"] / (sec_props["depth"] / 2.0)
            p_part = abs(chk["axial_demand"]) / p_cap
            m_part = abs(chk["moment_demand"]) / m_cap
            gov_mode = ("momen lentur" if lang == "id" else "bending moment") if m_part >= p_part else ("gaya aksial" if lang == "id" else "axial force")
            if chk["status"] == "FAIL":
                rec = optimize_steel_section(chk["axial_demand"], chk["moment_demand"])
                chk["recommended_section"] = rec
                if lang == "id":
                    parts.append(
                        f"{tid} ({desig}) GAGAL dengan D/C = {chk['ratio']:.2f} "
                        f"(aksial {p_part:.2f} + momen {m_part:.2f}, didominasi {gov_mode}). Rekomendasi profil: {rec}."
                    )
                else:
                    parts.append(
                        f"{tid} ({desig}) FAILS with D/C = {chk['ratio']:.2f} "
                        f"(axial {p_part:.2f} + moment {m_part:.2f}, governed by {gov_mode}). Recommended section: {rec}."
                    )
            else:
                if lang == "id":
                    parts.append(
                        f"{tid} ({desig}) sebenarnya AMAN (PASS) dengan D/C = {chk['ratio']:.2f} "
                        f"(aksial {p_part:.2f} + momen {m_part:.2f}, didominasi {gov_mode})."
                    )
                else:
                    parts.append(
                        f"{tid} ({desig}) actually PASSES with D/C = {chk['ratio']:.2f} "
                        f"(axial {p_part:.2f} + moment {m_part:.2f}, governed by {gov_mode})."
                    )

        analysis_summary = {
            "max_displacement_m": detail.max_displacement_m,
            "max_displacement_joint": detail.max_displacement_joint,
            "fundamental_frequency_hz": mres["frequencies"][0] if mres["frequencies"] else 0.0,
            "fundamental_period_s": mres["periods"][0] if mres["periods"] else 0.0,
            "member_forces": detail.member_forces,
            "displacements": detail.displacements,
            "reactions": detail.reactions,
            "member_stations": detail.member_stations,
            "load_case_id": detail.load_case_id,
        }
        return AgentResponse(
            message="\n".join(parts),
            model=model,
            tools_invoked=list(dict.fromkeys(tools)),
            citations=citations,
            analysis_summary=analysis_summary,
            design_checks=[{k: v for k, v in c.items() if k != "designation"} for c in design_checks],
            provider_used=provider_used,
            intent="explain_failure",
        )

    # Run solver when requested (or after create/modify if requested in the same prompt)
    need_solver = model is not None and (want_analyze or want_pdelta)
    if model is not None and need_solver:
        detail = linear_static_detailed(model)
        demands = design_demands(detail.member_stations)
        mres = modal_analysis_detailed(model, max_modes=6)
        tools.append("run_analysis")
        citations.append("6-DOF Direct Stiffness Solver & Generalized Eigenvalue Modal Analysis")

        analysis_summary = {
            "max_displacement_m": detail.max_displacement_m,
            "max_displacement_joint": detail.max_displacement_joint,
            "fundamental_frequency_hz": mres["frequencies"][0] if mres["frequencies"] else 0.0,
            "fundamental_period_s": mres["periods"][0] if mres["periods"] else 0.0,
            "member_forces": detail.member_forces,
            "displacements": detail.displacements,
            "reactions": detail.reactions,
            "member_stations": detail.member_stations,
            "load_case_id": detail.load_case_id,
        }

        if want_modal:
            tools.append("run_modal")
            analysis_summary["modal"] = mres
            if mres["frequencies"]:
                lines = []
                for idx, (f, t, pr) in enumerate(zip(mres["frequencies"], mres["periods"], mres["participation_ratios"])):
                    dom = _dominant_mode_direction(mres["mode_shapes"][idx]) if idx < len(mres["mode_shapes"]) else "X"
                    lines.append(f"Mode {idx + 1}: f = {_fmt_hz(f)}, T = {_fmt_s(t)}, mass X = {pr:.1f}%, dir = {dom}")
                parts.append("\n".join(lines[:6]))

        if want_pdelta:
            pd = p_delta(model)
            tools.append("run_p_delta")
            analysis_summary["p_delta"] = pd.model_dump()
            parts.append(
                f"P-Delta: konvergen = {'Ya' if pd.converged else 'Tidak'} ({pd.iterations} iterasi), maks perpindahan = {_fmt_mm(pd.roof_displacement)}, amplifikasi = {pd.amplification:.3f}x."
                if lang == "id"
                else f"P-Delta: converged = {'Yes' if pd.converged else 'No'} ({pd.iterations} iterations), max displacement = {_fmt_mm(pd.roof_displacement)}, amplification = {pd.amplification:.3f}x."
            )

        if want_disp or (intent == "create" and want_analyze) or (_has_any(normalized, _DATA_ANALYZE) and not want_forces and not want_modal):
            lc_label = detail.load_case_id or "LC1"
            f1_txt = _fmt_hz(mres["frequencies"][0]) if mres["frequencies"] else "--"
            t1_txt = _fmt_s(mres["periods"][0]) if mres["periods"] else "--"
            if lang == "id":
                parts.append(
                    f"Analisis ({lc_label}): perpindahan maks {_fmt_mm(detail.max_displacement_m)} di {detail.max_displacement_joint}; f₁ = {f1_txt} (T₁ = {t1_txt})."
                )
            else:
                parts.append(
                    f"Analysis ({lc_label}): max displacement {_fmt_mm(detail.max_displacement_m)} at {detail.max_displacement_joint}; f₁ = {f1_txt} (T₁ = {t1_txt})."
                )

        if want_forces:
            tools.append("query_member_forces")
            if followup_members:
                f_targets = followup_members
            else:
                explicit = _find_explicit_member_ids(prompt, model)
                if explicit:
                    f_targets = explicit
                elif selected_member_id and any(f.id == selected_member_id for f in model.frames):
                    f_targets = [selected_member_id]
                elif len(model.frames) <= 6:
                    f_targets = [f.id for f in model.frames]
                else:
                    ranked = sorted(model.frames, key=lambda fr: demands[fr.id]["moment"], reverse=True)
                    f_targets = [fr.id for fr in ranked[:6]]
            for fid in f_targets:
                f_sel = detail.member_forces.get(fid, [0.0] * 6)
                m_env = demands[fid]["moment"]
                parts.append(
                    f"{fid}: P = {_fmt_kn(f_sel[0])}, V2 = {_fmt_kn(f_sel[1])}, V3 = {_fmt_kn(f_sel[2])}, "
                    f"T = {_fmt_knm(f_sel[3])}, M2 = {_fmt_knm(f_sel[4])}, M3 = {_fmt_knm(f_sel[5])} (i-end); "
                    f"max |M| along member = {_fmt_knm(m_env)}."
                )

        if want_design:
            tools.append("run_steel_design")
            skipped: list[str] = []
            for frame in model.frames:
                sec = next((s for s in model.frame_sections if s.id == frame.section_id), None)
                desig = getattr(sec, "designation", None)
                if not desig or desig.upper() not in AISC_W_SHAPES:
                    skipped.append(frame.id)
                    continue
                d = demands[frame.id]
                check = check_steel_member(frame.id, d["axial"], d["moment"], designation=desig)
                design_checks.append(check.model_dump())

            if want_optim:
                tools.append("optimize_failing_sections")
                for check in design_checks:
                    if check["status"] == "FAIL":
                        check["recommended_section"] = optimize_steel_section(
                            check["axial_demand"], check["moment_demand"]
                        )

            citations.append("AISC 360 Steel Interaction Check")
            if design_checks:
                pass_cnt = sum(1 for c in design_checks if c["status"] == "PASS")
                gov = max(design_checks, key=lambda c: c["ratio"])
                line = (
                    f"AISC 360 (interaksi sederhana P/Py + M/My): {pass_cnt}/{len(design_checks)} aman; penentu {gov['member_id']} D/C = {gov['ratio']:.2f} ({gov['status']})."
                    if lang == "id"
                    else f"AISC 360 (simplified P/Py + M/My): {pass_cnt}/{len(design_checks)} pass; governing {gov['member_id']} D/C = {gov['ratio']:.2f} ({gov['status']})."
                )
                recs = [f"{c['member_id']} -> {c['recommended_section']}" for c in design_checks if c.get("recommended_section")]
                if recs:
                    line += (" Rekomendasi: " if lang == "id" else " Recommended: ") + ", ".join(recs) + "."
                if skipped:
                    line += (
                        f" (Dilewati non-W: {', '.join(skipped)})"
                        if lang == "id"
                        else f" (Skipped non-W: {', '.join(skipped)})"
                    )
                parts.append(line)

        if intent == "create":
            parts.append(
                "Langkah berikutnya: coba \"ganti B1 ke W14X68\", \"ubah beban jadi 25 kN/m\", atau \"jelaskan mode 1\"."
                if lang == "id"
                else "Next steps: try \"change C1 to W14X90\", \"set load to 25 kN/m\", or \"explain mode 1\"."
            )
    elif intent == "modify" and model is not None:
        parts.append(
            "Model diperbarui — jalankan analisis lagi (mis. \"analisis\" atau tab Analysis & Design) untuk memperbarui gaya dalam dan rasio D/C."
            if lang == "id"
            else "Model updated — run analysis again (e.g. \"analyze\" or the Analysis & Design tab) to refresh forces and D/C ratios."
        )

    if not parts:
        parts.append(_fallback_help(model, lang))

    return AgentResponse(
        message="\n".join(parts),
        model=model,
        tools_invoked=list(dict.fromkeys(tools)),
        citations=citations,
        analysis_summary=analysis_summary,
        design_checks=design_checks,
        provider_used=provider_used,
        intent=intent,
    )
