from datetime import datetime, time
from decimal import Decimal
from typing import Annotated

from pydantic import BaseModel, Field

from app.core.validators import optional_after_validator, validate_birth_year
from app.dtos.base import BaseSerializerModel
from app.models.users import AlcoholFrequency, DrivingFrequency, Gender, UserRole


class UserUpdateRequest(BaseModel):
    name: Annotated[str | None, Field(None, min_length=1, max_length=50)]
    birth_year: Annotated[int | None, Field(None), optional_after_validator(validate_birth_year)]
    gender: Gender | None = None
    voice_input_enabled: bool | None = None
    tts_enabled: bool | None = None


class UserInfoResponse(BaseSerializerModel):
    id: int
    email: str | None
    name: str | None
    birth_year: int | None
    gender: Gender | None
    role: UserRole
    voice_input_enabled: bool
    tts_enabled: bool
    is_demo: bool
    created_at: datetime


class LifeProfileRequest(BaseModel):
    occupation: Annotated[str | None, Field(None, max_length=50, description="예: 야간 택시 운전기사")]
    work_start_time: time | None = Field(None, description="HH:MM")
    work_end_time: time | None = Field(None, description="HH:MM")
    driving_hours_per_day: Annotated[Decimal | None, Field(None, ge=0, le=24, max_digits=4, decimal_places=1)]
    driving_frequency: DrivingFrequency | None = None
    alcohol_frequency: AlcoholFrequency | None = None
    discomfort_symptoms: list[Annotated[str, Field(max_length=100)]] = Field(
        default_factory=list, max_length=10, description="불편한 증상 (예: 감기약 먹고 졸음)"
    )
    supplements: list[Annotated[str, Field(max_length=100)]] = Field(
        default_factory=list, max_length=10, description="함께 먹는 약·건강기능식품"
    )
    consent_to_use: bool = Field(description="생활정보 수집·활용 동의 (LIFE_INFO_USE). 처음 저장할 때 true 필요")


class LifeProfileResponse(BaseSerializerModel):
    occupation: str | None
    work_start_time: time | None
    work_end_time: time | None
    driving_hours_per_day: float | None
    driving_frequency: DrivingFrequency | None
    alcohol_frequency: AlcoholFrequency | None
    discomfort_symptoms: list[str]
    supplements: list[str]
    updated_at: datetime
