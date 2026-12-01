"""Input contract for 石材切片开放孔隙率外推."""
from pydantic import BaseModel, ConfigDict, Field


SLUG = 'yangyang-stone-porosity'
TITLE = '石材切片开放孔隙率外推'
METHOD = '折外堆叠回归'
TEAM = '蒙川石材工程实验站样片组'
WORKFLOW = '冷冻前按干密度、回波、吸液速率和细纹宽度推测孔隙率。缓砂片偏线性，开裂片在高吸液区出现非线性，单一模型在两端误差大。'
DOWNSTREAM = '向饱水复验岗交接孔隙率估计、两基模型分歧和需要重做吸液试验的样片。'
RESOURCE = 'stone-coupon-probes'
SAMPLE_FILE = 'limestone-coupon-a23.csv'
MIN_ROWS = 35


PRIMARY_OUTPUT = 'estimated_porosity_pct'


class Observation(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True, allow_inf_nan=False, strict=True)
    id: str = Field(min_length=1, max_length=48, pattern=r"^[A-Za-z0-9._-]+$")
    dry_density: float = Field(ge=1, le=3.8)
    echo_speed: float = Field(ge=500, le=7500)
    capillary_rate: float = Field(ge=0, le=12)
    fissure_mm: float = Field(ge=0, le=2)
    porosity_pct: float = Field(ge=0, le=55)


class Parameters(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False, strict=True)
    meta_alpha: float = Field(2, ge=0.01, le=30)


def normalize(rows):
    identifiers = {row["id"] for row in rows}
    if len(identifiers) != len(rows):
        raise ValueError("Observation IDs must be unique within a batch.")
    return rows
