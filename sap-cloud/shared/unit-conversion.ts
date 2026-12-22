export type UnitSystem =
  | "SI"
  | "kN_m_C"
  | "kip_ft_F"
  | "kip_in_F"
  | "Tonf_m_C";

export type QuantityKind =
  | "length"
  | "force"
  | "area"
  | "volume"
  | "moment"
  | "stress"
  | "force_per_length"
  | "force_per_area"
  | "mass"
  | "acceleration"
  | "time"
  | "stiffness"
  | "temperature"
  | "temperature_difference";

const LENGTH_FACTORS: Record<UnitSystem, number> = {
  SI: 1,
  kN_m_C: 1,
  kip_ft_F: 0.3048,
  kip_in_F: 0.0254,
  Tonf_m_C: 1,
};

const BASE_FACTORS: Partial<Record<QuantityKind, Record<UnitSystem, number>>> = {
  force: {
    SI: 1,
    kN_m_C: 1000,
    kip_ft_F: 4448.2216152605,
    kip_in_F: 4448.2216152605,
    Tonf_m_C: 9806.65,
  },
  moment: {
    SI: 1,
    kN_m_C: 1000,
    kip_ft_F: 1355.8179483314004,
    kip_in_F: 112.984829351,
    Tonf_m_C: 9806.65,
  },
  stress: {
    SI: 1,
    kN_m_C: 1000,
    kip_ft_F: 47880.25898033584,
    kip_in_F: 6894757.293168,
    Tonf_m_C: 9806.65,
  },
  force_per_length: {
    SI: 1,
    kN_m_C: 1000,
    kip_ft_F: 14593.902937206364,
    kip_in_F: 175126.8352464756,
    Tonf_m_C: 9806.65,
  },
  force_per_area: {
    SI: 1,
    kN_m_C: 1000,
    kip_ft_F: 47880.25898033584,
    kip_in_F: 6894757.293168,
    Tonf_m_C: 9806.65,
  },
  mass: {
    SI: 1,
    kN_m_C: 101.97162129779283,
    kip_ft_F: 14.593902937206364,
    kip_in_F: 175.12683524647564,
    Tonf_m_C: 1000,
  },
  acceleration: LENGTH_FACTORS,
  time: {
    SI: 1,
    kN_m_C: 1,
    kip_ft_F: 1,
    kip_in_F: 1,
    Tonf_m_C: 1,
  },
  stiffness: {
    SI: 1,
    kN_m_C: 1000,
    kip_ft_F: 14593.902937206364,
    kip_in_F: 175126.8352464756,
    Tonf_m_C: 9806.65,
  },
};

export class UnsupportedConversion extends Error {
  constructor(message: string) {
    super(message);
    this.name = "UnsupportedConversion";
  }
}

export function convert(
  value: number,
  quantity: QuantityKind,
  fromSystem: UnitSystem,
  toSystem: UnitSystem,
): number {
  if (!Number.isFinite(value)) {
    throw new UnsupportedConversion("value must be a finite number");
  }
  if (quantity === "temperature" || quantity === "temperature_difference") {
    return convertTemperature(value, quantity, fromSystem, toSystem);
  }
  if (quantity === "length") {
    return value * LENGTH_FACTORS[fromSystem] / LENGTH_FACTORS[toSystem];
  }
  if (quantity === "area") {
    return value * LENGTH_FACTORS[fromSystem] ** 2 / LENGTH_FACTORS[toSystem] ** 2;
  }
  if (quantity === "volume") {
    return value * LENGTH_FACTORS[fromSystem] ** 3 / LENGTH_FACTORS[toSystem] ** 3;
  }
  const factors = BASE_FACTORS[quantity];
  if (!factors) {
    throw new UnsupportedConversion(`Unsupported quantity kind '${quantity}'`);
  }
  return value * factors[fromSystem] / factors[toSystem];
}

export function toSi(
  value: number,
  quantity: QuantityKind,
  fromSystem: UnitSystem,
): number {
  return convert(value, quantity, fromSystem, "SI");
}

export function fromSi(
  value: number,
  quantity: QuantityKind,
  toSystem: UnitSystem,
): number {
  return convert(value, quantity, "SI", toSystem);
}

export function convertTemperature(
  value: number,
  kind: "temperature" | "temperature_difference",
  fromSystem: UnitSystem,
  toSystem: UnitSystem,
): number {
  if (kind === "temperature_difference") {
    const sourceFactor = temperatureDifferenceFactor(fromSystem);
    const targetFactor = temperatureDifferenceFactor(toSystem);
    return value * sourceFactor / targetFactor;
  }
  const kelvin = toKelvin(value, fromSystem);
  return fromKelvin(kelvin, toSystem);
}

function toKelvin(value: number, system: UnitSystem): number {
  if (system === "SI") return value;
  if (system === "kN_m_C" || system === "Tonf_m_C") return value + 273.15;
  if (system === "kip_ft_F" || system === "kip_in_F") {
    return (value - 32) * 5 / 9 + 273.15;
  }
  throw new UnsupportedConversion(`Unsupported unit system '${system}'`);
}

function fromKelvin(value: number, system: UnitSystem): number {
  if (system === "SI") return value;
  if (system === "kN_m_C" || system === "Tonf_m_C") return value - 273.15;
  if (system === "kip_ft_F" || system === "kip_in_F") {
    return (value - 273.15) * 9 / 5 + 32;
  }
  throw new UnsupportedConversion(`Unsupported unit system '${system}'`);
}

function temperatureDifferenceFactor(system: UnitSystem): number {
  if (system === "SI" || system === "kN_m_C" || system === "Tonf_m_C") return 1;
  if (system === "kip_ft_F" || system === "kip_in_F") return 5 / 9;
  throw new UnsupportedConversion(`Unsupported unit system '${system}'`);
}
