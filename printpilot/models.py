from datetime import date
from decimal import Decimal
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

Unit = Literal["book", "booklet", "diary", "copy", "file", "sheet", "piece"]
SPEC_FIELDS = ("width", "height", "dimension_unit", "material", "gsm", "pages", "sides", "colour", "finish")
SPEC_LABELS = dict(zip(SPEC_FIELDS, ("Width", "Height", "Dimension unit", "Paper or material", "GSM", "Page count", "Printing sides", "Colour specification", "Binding or finish")))


class Model(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True, validate_default=True)


class Version(Model):
    version: int = Field(ge=1)


class Customer(Model):
    name: str = Field(min_length=1, max_length=120)
    kind: Literal["Customer", "Dealer"] = "Customer"
    email: str = Field(default="", max_length=160, pattern=r"^(?:[^\s@]+@[^\s@]+\.[^\s@]+)?$")
    phone: str = Field(default="", max_length=32)
    aliases: list[Annotated[str,Field(min_length=1,max_length=120)]] = Field(default_factory=list,max_length=10)
    notes: str = Field(default="", max_length=1000)


class CustomerUpdate(Customer, Version):
    """Full update to a customer record with optimistic concurrency."""


class Product(Model):
    name: str = Field(min_length=1, max_length=100)
    unit: Unit
    required: list[Literal["width", "height", "dimension_unit", "material", "gsm", "pages", "sides", "colour", "finish"]] = Field(default_factory=list, max_length=9)
    artwork_required: bool = True
    stock_id: int | None = Field(default=None, gt=0)
    stock_per_unit: Decimal = Field(default=0, ge=0, le=1000000, decimal_places=4)
    stock_mode: Literal["per_unit", "per_page"] = "per_unit"

    @model_validator(mode="after")
    def stock_rule(self):
        if bool(self.stock_id) != bool(self.stock_per_unit):
            raise ValueError("Select material stock and enter its positive consumption rate together.")
        if self.stock_id and self.stock_mode == "per_page" and "pages" not in self.required:
            raise ValueError("Per-page stock consumption requires page count.")
        return self


class Rate(Model):
    product_id: int = Field(gt=0)
    min_qty: int = Field(default=1, gt=0)
    max_qty: int | None = Field(default=None, gt=0)
    unit_rate: Decimal = Field(ge=0, le=1000000, decimal_places=4)
    setup: Decimal = Field(default=0, ge=0, le=10000000, decimal_places=2)
    finishing: Decimal = Field(default=0, ge=0, le=10000000, decimal_places=2)
    tax_percent: Decimal = Field(default=0, ge=0, le=100, decimal_places=2)
    spec: str = Field(default="", max_length=120, description="Optional exact material match")

    @model_validator(mode="after")
    def quantity_range(self):
        if self.max_qty is not None and self.max_qty < self.min_qty:
            raise ValueError("Maximum quantity must be at least the minimum quantity.")
        return self


class Stock(Model):
    name: str = Field(min_length=1, max_length=100)
    unit: str = Field(min_length=1, max_length=30)
    quantity: Decimal = Field(ge=0, le=1000000000, decimal_places=4)
    reorder_level: Decimal = Field(default=0, ge=0, le=1000000000, decimal_places=4)


class Specifications(Model):
    width: Decimal | None = Field(default=None, gt=0, le=10000, decimal_places=3)
    height: Decimal | None = Field(default=None, gt=0, le=10000, decimal_places=3)
    dimension_unit: Literal["mm", "cm", "in"] | None = None
    material: str | None = Field(default=None, min_length=1, max_length=120)
    gsm: int | None = Field(default=None, ge=10, le=2000)
    pages: int | None = Field(default=None, gt=0, le=10000)
    sides: Literal["single", "double"] | None = None
    colour: str | None = Field(default=None, min_length=1, max_length=100)
    finish: str | None = Field(default=None, min_length=1, max_length=120)


class Item(Model):
    product_id: int | None = Field(default=None, gt=0)
    quantity: int | None = Field(default=None, gt=0, le=1000000)
    specs: Specifications = Field(default_factory=Specifications)


class Draft(Model):
    customer_id: int | None = Field(default=None, gt=0)
    items: list[Item] = Field(default_factory=lambda: [Item()], min_length=1, max_length=20)
    due: date | None = None
    notes: str = Field(default="", max_length=2000)
    artwork_reference: str = Field(default="", max_length=300)
    discount: Decimal = Field(default=0, ge=0, le=10000000, decimal_places=2)
    advance: Decimal = Field(default=0, ge=0, le=10000000, decimal_places=2)


class DraftEdit(Version):
    draft: Draft


class Message(Model):
    text: str = Field(min_length=1, max_length=4500)
    draft_id: int | None = Field(default=None, gt=0)
    version: int | None = Field(default=None, gt=0)
    source: str | None = Field(default=None, max_length=40)


class QuoteLine(Model):
    product: str
    rate_id: int
    rate_version: int
    unit: Unit
    quantity: int
    unit_rate: Decimal
    base: Decimal
    setup: Decimal
    finishing: Decimal
    tax_percent: Decimal


class Quote(Model):
    lines: list[QuoteLine]
    subtotal: Decimal
    discount: Decimal
    tax: Decimal
    total: Decimal
    advance: Decimal
    balance: Decimal


class Payment(Version):
    amount: Decimal = Field(gt=0, le=10000000, decimal_places=2)
    method: Literal["Cash", "UPI", "Bank transfer", "Card", "Other"]
    note: str = Field(default="", max_length=500)


class Approval(Version):
    note: str = Field(min_length=1, max_length=1000)


class CustomerApprovalDecision(Approval):
    accept: bool


class MaterialUsage(Model):
    material_id: int = Field(gt=0)
    quantity: Decimal = Field(ge=0, le=1000000000, decimal_places=4)


class Transition(Version):
    status: Literal["In Production", "Ready", "Delivered", "Cancelled", "Archived"]
    reason: str = Field(default="", max_length=1000)
    materials: list[MaterialUsage] | None = Field(default=None, max_length=20)


class Business(Model):
    name: str = Field(min_length=1, max_length=120)
    address: str = Field(default="", max_length=250)
    email: str = Field(default="", max_length=160, pattern=r"^(?:[^\s@]+@[^\s@]+\.[^\s@]+)?$")
    phone: str = Field(default="", max_length=40)
    footer: str = Field(default="", max_length=250)
    session_hours: int = Field(default=8, ge=1, le=24)


class IntegrationConfig(Model):
    telegram: bool = True
    whatsapp: bool = False
    email: bool = True
    sheets: bool = True


class AutomationConfig(Model):
    briefing_enabled: bool = False
    owner_chat_id: str = Field(default="", pattern=r"^(?:[1-9][0-9]{0,15})?$")
    briefing_time: str = Field(default="08:00", pattern=r"^(?:[01][0-9]|2[0-3]):[0-5][0-9]$")
    artwork_reminders_enabled: bool = False
    artwork_reminder_hours: int = Field(default=24, ge=1, le=168)
    artwork_risk_days: int = Field(default=1, ge=0, le=14)

    @model_validator(mode="after")
    def briefing_recipient(self):
        if self.briefing_enabled and not self.owner_chat_id:
            raise ValueError("Enter your private Telegram chat ID to enable the briefing.")
        return self


class NotificationRequest(Model):
    order_id: int = Field(gt=0)
    kind: Literal["confirmation", "reminder"]
    channel: Literal["telegram", "email", "sheets"]


class Admin(Model):
    username: str = Field(min_length=3, max_length=40, pattern=r"^[a-zA-Z0-9_.-]+$")
    password: str = Field(min_length=12, max_length=128)


class AdminEdit(Version):
    username: str = Field(min_length=3, max_length=40, pattern=r"^[a-zA-Z0-9_.-]+$")
    active: bool


class ResetPassword(Version):
    password: str = Field(min_length=12, max_length=128)


class StrictExtraction(Model):
    customer: str | None
    product: str | None
    quantity: int | None
    width: float | None
    height: float | None
    dimension_unit: str | None
    material: str | None
    gsm: int | None
    pages: int | None
    sides: str | None
    colour: str | None
    finish: str | None
    deadline: str | None
    artwork_reference: str | None
    notes: str | None
    repeat: bool
    order_number: str | None
    request_kind: Literal["intake", "query"]
