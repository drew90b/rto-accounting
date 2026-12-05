"""
Shop operations, slice 1: parts orders, shipments and receiving (docs/specs/shop-operations-spec.md).

These tables hold shop records only. Nothing here is an expense: money stays in purchases/transactions, and a
ShopOrder merely points at an existing Purchase. A line points at an existing Unit and never changes it.

Nothing is edited in place or deleted: a receipt or shipment is voided, and the remainder of a line is cancelled,
each with who, when and why (REQ-SO-08).
"""
from datetime import datetime

from sqlalchemy import (
    Boolean, CheckConstraint, Column, Date, DateTime, ForeignKey, Integer, String, Text, UniqueConstraint,
)
from sqlalchemy import false as sa_false
from sqlalchemy.orm import relationship

from app.database import Base


class ShopLocation(Base):
    """A named shelf or bin. Administrator-managed list (DEC-SO-07)."""
    __tablename__ = "shop_locations"

    id = Column(Integer, primary_key=True, index=True)
    name = Column(String(60), nullable=False)
    name_key = Column(String(60), nullable=False, unique=True)   # lower-cased, trimmed: "bin b3" and "Bin B3" are one place
    active = Column(Boolean, nullable=False, default=True)
    created_by_user_id = Column(Integer, ForeignKey("users.id"), nullable=False)
    created_at = Column(DateTime, nullable=False, default=datetime.utcnow)


class ShopOrder(Base):
    """One order placed with one vendor. Lines may be for different vehicles."""
    __tablename__ = "shop_orders"

    id = Column(Integer, primary_key=True, index=True)
    vendor_id = Column(Integer, ForeignKey("vendors.id"), nullable=False, index=True)
    order_reference = Column(String(100), nullable=False, default="")   # the vendor's order number, as written
    # The existing expense record for this order, if someone has linked it. Never created or changed from here.
    purchase_id = Column(Integer, ForeignKey("purchases.id"), nullable=True, index=True)
    purchase_linked_by_user_id = Column(Integer, ForeignKey("users.id"), nullable=True)
    purchase_linked_at = Column(DateTime, nullable=True)
    created_by_user_id = Column(Integer, ForeignKey("users.id"), nullable=False)
    created_at = Column(DateTime, nullable=False, default=datetime.utcnow)

    vendor = relationship("Vendor")
    purchase = relationship("Purchase")
    lines = relationship("ShopOrderLine", back_populates="order", order_by="ShopOrderLine.id")
    shipments = relationship("ShopShipment", back_populates="order", order_by="ShopShipment.id")

    @property
    def label(self) -> str:
        return f"Order #{self.id}" + (f" ({self.order_reference})" if self.order_reference else "")


class ShopOrderLine(Base):
    """One part, in a whole-number quantity, for exactly one existing vehicle."""
    __tablename__ = "shop_order_lines"
    __table_args__ = (
        CheckConstraint("quantity_ordered >= 1", name="ck_shop_line_quantity"),
        CheckConstraint("quantity_cancelled >= 0", name="ck_shop_line_cancelled"),
    )

    id = Column(Integer, primary_key=True, index=True)
    order_id = Column(Integer, ForeignKey("shop_orders.id"), nullable=False, index=True)
    unit_id = Column(Integer, ForeignKey("units.id"), nullable=False, index=True)
    description = Column(String(200), nullable=False)
    quantity_ordered = Column(Integer, nullable=False)
    # Units an administrator has said are not coming. They stop being outstanding; the line itself stays.
    quantity_cancelled = Column(Integer, nullable=False, default=0)
    cancelled_by_user_id = Column(Integer, ForeignKey("users.id"), nullable=True)
    cancelled_at = Column(DateTime, nullable=True)
    cancel_reason = Column(Text, nullable=True)
    # Set when the line was created (or adopted) from the Purchases form. Unique: one purchase tracks at most one line this
    # way, so saving the purchase again can never add a second line (REQ-SO-14).
    source_purchase_id = Column(Integer, ForeignKey("purchases.id"), nullable=True, unique=True)
    # "delivery": the part is on its way. "in_hand": the buyer already has it and only quantity and location need confirming.
    # Either way it counts as outstanding until the receiving step records it.
    fulfilment = Column(String(20), nullable=False, default="delivery")
    created_by_user_id = Column(Integer, ForeignKey("users.id"), nullable=False)
    created_at = Column(DateTime, nullable=False, default=datetime.utcnow)

    order = relationship("ShopOrder", back_populates="lines")
    unit = relationship("Unit")
    source_purchase = relationship("Purchase", foreign_keys=[source_purchase_id])
    receipts = relationship("ShopReceipt", back_populates="line", order_by="ShopReceipt.id")
    shipment_lines = relationship("ShopShipmentLine", back_populates="line", order_by="ShopShipmentLine.id")
    created_by = relationship("User", foreign_keys=[created_by_user_id])
    cancelled_by = relationship("User", foreign_keys=[cancelled_by_user_id])


class ShopShipment(Base):
    """One package of an order."""
    __tablename__ = "shop_shipments"

    id = Column(Integer, primary_key=True, index=True)
    order_id = Column(Integer, ForeignKey("shop_orders.id"), nullable=False, index=True)
    tracking = Column(String(300), nullable=False)       # a tracking number or a link, exactly as entered
    expected_date = Column(Date, nullable=True)
    created_by_user_id = Column(Integer, ForeignKey("users.id"), nullable=False)
    created_at = Column(DateTime, nullable=False, default=datetime.utcnow)
    voided_by_user_id = Column(Integer, ForeignKey("users.id"), nullable=True)
    voided_at = Column(DateTime, nullable=True)
    void_reason = Column(Text, nullable=True)

    order = relationship("ShopOrder", back_populates="shipments")
    lines = relationship("ShopShipmentLine", back_populates="shipment", order_by="ShopShipmentLine.id")
    created_by = relationship("User", foreign_keys=[created_by_user_id])
    voided_by = relationship("User", foreign_keys=[voided_by_user_id])

    @property
    def is_link(self) -> bool:
        return self.tracking.lower().startswith(("http://", "https://"))


class ShopShipmentLine(Base):
    """How many units of a line travel in a shipment."""
    __tablename__ = "shop_shipment_lines"
    __table_args__ = (
        UniqueConstraint("shipment_id", "line_id", name="uq_shop_shipment_line"),
        CheckConstraint("quantity >= 1", name="ck_shop_shipment_line_quantity"),
    )

    id = Column(Integer, primary_key=True, index=True)
    shipment_id = Column(Integer, ForeignKey("shop_shipments.id"), nullable=False, index=True)
    line_id = Column(Integer, ForeignKey("shop_order_lines.id"), nullable=False, index=True)
    quantity = Column(Integer, nullable=False)

    shipment = relationship("ShopShipment", back_populates="lines")
    line = relationship("ShopOrderLine", back_populates="shipment_lines")


class ShopReceipt(Base):
    """One receiving event for one line. submission_token makes a repeated form submission count once (REQ-SO-05)."""
    __tablename__ = "shop_receipts"
    __table_args__ = (
        CheckConstraint("quantity_usable >= 0", name="ck_shop_receipt_usable"),
        CheckConstraint("quantity_unusable >= 0", name="ck_shop_receipt_unusable"),
        CheckConstraint("quantity_usable + quantity_unusable >= 1", name="ck_shop_receipt_something"),
        # Usable parts go somewhere: a shelf or bin, or inside the line's own vehicle (migration so04). Never both.
        CheckConstraint("quantity_usable = 0 OR location_id IS NOT NULL OR stored_inside_vehicle", name="ck_shop_receipt_location"),
        CheckConstraint("NOT (stored_inside_vehicle AND (location_id IS NOT NULL OR quantity_usable = 0))", name="ck_shop_receipt_one_place"),
    )

    id = Column(Integer, primary_key=True, index=True)
    line_id = Column(Integer, ForeignKey("shop_order_lines.id"), nullable=False, index=True)
    shipment_id = Column(Integer, ForeignKey("shop_shipments.id"), nullable=True)
    quantity_usable = Column(Integer, nullable=False)
    quantity_unusable = Column(Integer, nullable=False, default=0)
    location_id = Column(Integer, ForeignKey("shop_locations.id"), nullable=True)
    # True when the usable parts went inside the line's own vehicle instead of a shelf or bin. The vehicle is never stored
    # here: it is always the line's existing vehicle link, so it cannot drift from it.
    stored_inside_vehicle = Column(Boolean, nullable=False, default=False, server_default=sa_false())
    note = Column(Text, nullable=True)
    submission_token = Column(String(64), nullable=False, unique=True)
    received_by_user_id = Column(Integer, ForeignKey("users.id"), nullable=False)
    received_at = Column(DateTime, nullable=False, default=datetime.utcnow)
    voided_by_user_id = Column(Integer, ForeignKey("users.id"), nullable=True)
    voided_at = Column(DateTime, nullable=True)
    void_reason = Column(Text, nullable=True)

    line = relationship("ShopOrderLine", back_populates="receipts")
    shipment = relationship("ShopShipment")
    location = relationship("ShopLocation")
    received_by = relationship("User", foreign_keys=[received_by_user_id])
    voided_by = relationship("User", foreign_keys=[voided_by_user_id])

    @property
    def place_label(self) -> str:
        """Where the usable parts are: the bin's name, or the vehicle they were put inside (identity only, REQ-SO-10)."""
        if self.stored_inside_vehicle:
            u = self.line.unit
            who = (u.unit_id or f"Unit {u.id}") if u is not None else ""
            desc = " ".join(str(x) for x in (u.year, u.make, u.model) if x) if u is not None else ""
            return "the vehicle (" + ", ".join(x for x in (who, desc) if x) + ")" if who else "the vehicle"
        return self.location.name if self.location is not None else ""
