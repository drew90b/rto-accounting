import enum


class BusinessLine(str, enum.Enum):
    car = "car"
    golf_cart = "golf_cart"
    # Expense-only lines (general expenses). A unit, sale, or repair job is
    # always car or golf_cart — see ASSET_BUSINESS_LINES.
    shared = "shared"
    unallocated = "unallocated"


# The lines a unit, sale, or repair job can belong to.
ASSET_BUSINESS_LINES = [BusinessLine.car, BusinessLine.golf_cart]


class UnitType(str, enum.Enum):
    car = "car"
    golf_cart = "golf_cart"


class UnitStatus(str, enum.Enum):
    acquired = "acquired"
    in_inspection = "in_inspection"
    in_repair = "in_repair"
    waiting_parts = "waiting_parts"
    frontline_ready = "frontline_ready"
    sold = "sold"
    leased_rto_active = "leased_rto_active"
    closed = "closed"
    returned_special_review = "returned_special_review"


class CustomerStatus(str, enum.Enum):
    active = "active"
    inactive = "inactive"


class RepairJobType(str, enum.Enum):
    internal_recon = "internal_recon"
    customer_repair = "customer_repair"
    customer_support_repair = "customer_support_repair"


class RepairJobStatus(str, enum.Enum):
    open = "open"
    in_progress = "in_progress"
    waiting_parts = "waiting_parts"
    complete = "complete"
    cancelled = "cancelled"


class SaleStatus(str, enum.Enum):
    pending = "pending"
    complete = "complete"
    cancelled = "cancelled"


class LeaseStatus(str, enum.Enum):
    active = "active"
    paid_off = "paid_off"
    defaulted = "defaulted"
    cancelled = "cancelled"


class DelinquencyStatus(str, enum.Enum):
    current = "current"
    late = "late"
    delinquent = "delinquent"
    default = "default"


class PaymentFrequency(str, enum.Enum):
    weekly = "weekly"
    bi_weekly = "bi_weekly"
    monthly = "monthly"


class PaymentMethod(str, enum.Enum):
    cash = "cash"
    check = "check"
    card = "card"
    transfer = "transfer"
    other = "other"


class TransactionType(str, enum.Enum):
    purchase = "purchase"
    sale = "sale"
    charge = "charge"
    collection = "collection"
    repair_revenue = "repair_revenue"
    parts_revenue = "parts_revenue"
    labor_cost = "labor_cost"
    materials_cost = "materials_cost"
    overhead = "overhead"
    adjustment = "adjustment"


class RevenueStream(str, enum.Enum):
    golf_cart_sale = "golf_cart_sale"
    golf_cart_repair = "golf_cart_repair"
    golf_cart_parts_sale = "golf_cart_parts_sale"
    car_sale = "car_sale"
    car_rto_lease = "car_rto_lease"
    car_repair = "car_repair"


class UserRole(str, enum.Enum):
    admin = "admin"
    employee = "employee"


class PurchaseEventAction(str, enum.Enum):
    created = "created"
    edited = "edited"
    receipt_added = "receipt_added"
    reviewed = "reviewed"
    reopened = "reopened"
    kept_unlinked = "kept_unlinked"    # an administrator recorded that an unmatched stock number stays unlinked


class ReviewStatus(str, enum.Enum):
    pending = "pending"
    reviewed = "reviewed"
    approved = "approved"


class ExceptionTxnStatus(str, enum.Enum):
    none = "none"
    flagged = "flagged"
    resolved = "resolved"


class LinkedRecordType(str, enum.Enum):
    transaction = "transaction"
    unit = "unit"
    repair_job = "repair_job"
    sale = "sale"
    lease_account = "lease_account"
    payment = "payment"
    purchase = "purchase"


class ExceptionType(str, enum.Enum):
    missing_receipt = "missing_receipt"
    missing_assignment = "missing_assignment"
    missing_coding = "missing_coding"
    duplicate_suspected = "duplicate_suspected"
    review_needed = "review_needed"
    invalid_status_transition = "invalid_status_transition"
    inventory_variance = "inventory_variance"
    close_blocker = "close_blocker"
    missing_revenue_stream = "missing_revenue_stream"
    unmatched_customer_payment = "unmatched_customer_payment"
    negative_balance_inconsistency = "negative_balance_inconsistency"
    missing_linked_unit_or_customer = "missing_linked_unit_or_customer"


class ExceptionStatus(str, enum.Enum):
    open = "open"
    in_review = "in_review"
    resolved = "resolved"
    dismissed = "dismissed"


class PurchaseCategory(str, enum.Enum):
    """
    Verbatim expense-category options from the legacy Google Purchase Order
    Form. Preserved as-is (including inconsistent quoting/capitalization) so
    the Purchases module is a drop-in replacement — do not normalize these.

    The four general_expense_* categories are NOT from the legacy form. They
    record operating spending that is not a vehicle or parts purchase, and
    never create a Unit.
    """
    parts_rto_car_repair = 'PARTS - "RTO" car parts (Repair)'
    parts_rto_car_wip = 'PARTS - "RTO" - Car parTs (WIP)'
    parts_flip_car_repair = 'PARTS - "Flip" - Car Parts (Repair)'
    parts_flip_car_wip = 'PARTS - "Flip" - Car Parts (WIP)'
    parts_flip_golf_cart_build = 'PARTS - "Flip" - Golf Cart Parts - (Built to sell)'
    parts_golf_cart_repair = 'PARTS - "Repairs" - Golf Cart Parts - (repairs only)'
    auction_car_rto = "AUCTION - Purchased Cars (RTO)"
    auction_car_flip = 'AUCTION - Purchased Cars ("Flip")'
    auction_golf_cart_flip = 'AUCTION - Purchased Golf Carts - ("Flip")'
    general_expense_car = "EXPENSE - General operating (Car)"
    general_expense_golf_cart = "EXPENSE - General operating (Golf Cart)"
    general_expense_shared = "EXPENSE - General operating (Shared)"
    general_expense_unsure = "EXPENSE - Not sure (needs review)"


class InvoiceType(str, enum.Enum):
    sale = "sale"
    repair = "repair"
    rto_payment = "rto_payment"


class InvoiceStatus(str, enum.Enum):
    open = "open"
    paid = "paid"


class OpeningSection(str, enum.Enum):
    cash = "cash"
    other_asset = "other_asset"
    debt = "debt"
    commitment = "commitment"
    not_reported = "not_reported"


class OpeningFigureStatus(str, enum.Enum):
    """What the snapshot knows about a figure. There is deliberately no verified value:
    nothing in the Opening Snapshot is checked against independent evidence."""
    reported = "reported"
    pending = "pending"


class OpeningEntryType(str, enum.Enum):
    clarification = "clarification"
    correction = "correction"
    evidence_added = "evidence_added"
    withdrawal = "withdrawal"


class OpeningEvidenceKind(str, enum.Enum):
    message_from_steve = "message_from_steve"
    bank_screenshot = "bank_screenshot"
    bank_statement = "bank_statement"
    frazer_report = "frazer_report"
    lender_statement = "lender_statement"
    other = "other"
