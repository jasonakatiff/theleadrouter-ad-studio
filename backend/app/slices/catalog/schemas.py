"""Pydantic contracts and read-only snapshot DTOs for the catalog slice."""

from __future__ import annotations

from datetime import datetime
from typing import List, Optional, TypedDict

from pydantic import BaseModel, ConfigDict, Field


class BrandProductBase(BaseModel):
    name: str
    description: Optional[str] = None
    product_shots: Optional[List[str]] = Field(default_factory=list)


class BrandProductCreate(BrandProductBase):
    id: Optional[str] = None


class BrandProductResponse(BrandProductBase):
    model_config = ConfigDict(from_attributes=True)

    id: str
    brand_id: str
    created_at: datetime


class BrandColors(BaseModel):
    primary: str
    secondary: str
    highlight: str


class BrandBase(BaseModel):
    name: str
    logo: Optional[str] = None
    voice: Optional[str] = None


class BrandCreate(BaseModel):
    id: Optional[str] = None
    name: str
    logo: Optional[str] = None
    voice: Optional[str] = None
    colors: BrandColors
    products: Optional[List[BrandProductCreate]] = Field(default_factory=list)
    profileIds: Optional[List[str]] = Field(default_factory=list)


class BrandUpdate(BrandCreate):
    pass


class BrandResponse(BrandBase):
    model_config = ConfigDict(from_attributes=True)

    id: str
    colors: BrandColors
    created_at: datetime
    updated_at: datetime
    products: List[BrandProductResponse] = Field(default_factory=list)
    profileIds: List[str] = Field(default_factory=list)


class ProductBase(BaseModel):
    name: str
    description: Optional[str] = None
    product_shots: Optional[List[str]] = Field(default_factory=list)
    default_url: Optional[str] = None


class ProductCreate(ProductBase):
    id: Optional[str] = None
    brand_id: str


class ProductUpdate(ProductBase):
    pass


class ProductResponse(ProductBase):
    model_config = ConfigDict(from_attributes=True)

    id: str
    brand_id: str
    created_at: datetime


class CustomerProfileBase(BaseModel):
    name: str
    demographics: str = ""
    painPoints: str = ""
    goals: str = ""


class CustomerProfileCreate(CustomerProfileBase):
    id: Optional[str] = None


class CustomerProfileResponse(CustomerProfileBase):
    model_config = ConfigDict(from_attributes=True)

    id: str
    created_at: datetime


class BrandSnapshot(TypedDict):
    id: str
    workspace_id: str
    name: str
    logo: Optional[str]
    voice: Optional[str]
    colors: dict[str, Optional[str]]
    profileIds: list[str]


class ProductSnapshot(TypedDict):
    id: str
    workspace_id: str
    brand_id: str
    name: str
    description: Optional[str]
    product_shots: list[str]
    default_url: Optional[str]
