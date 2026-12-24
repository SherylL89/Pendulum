from datetime import date, datetime
from decimal import Decimal

from sqlalchemy import (
    JSON, CheckConstraint, Column, DateTime, Float, ForeignKey, ForeignKeyConstraint, Integer, LargeBinary, Numeric, String, Text,
    Index, Table, UniqueConstraint, false, func, true,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from db import Base

# Schema changes go through Alembic (migrations/), never create_all().

# ───────────────────────── v1 (legacy) ─────────────────────────
# Kept so existing endpoints keep working until later phases replace them.

class Tenant(Base):
    __tablename__ = "tenants"
    company: Mapped[str] = mapped_column(String(120), server_default="")
    setup_step: Mapped[int] = mapped_column(server_default="1")
    report_counts: Mapped[dict | None] = mapped_column(JSON, deferred=True)
    assortment_report: Mapped[dict | None] = mapped_column(JSON, deferred=True)
    markdown_report: Mapped[dict | None] = mapped_column(JSON, deferred=True)
    watchlist_refresh: Mapped[dict | None] = mapped_column(JSON, deferred=True)
    plan: Mapped[str] = mapped_column(String(20), server_default="free")  # a key of plans.json
    stripe_customer_id: Mapped[str | None] = mapped_column(String(255), unique=True, index=True)
    id: Mapped[int] = mapped_column(primary_key=True)


class TenantOwned:
    tenant_id: Mapped[int] = mapped_column(ForeignKey("tenants.id"), index=True)


class User(TenantOwned, Base):
    __tablename__ = "users"
    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(120))
    email: Mapped[str] = mapped_column(String(255), unique=True)
    role: Mapped[str] = mapped_column(String(20), default="member")
    password_hash: Mapped[str | None] = mapped_column(String(60), deferred=True)
    digest_unsubscribed: Mapped[bool] = mapped_column(server_default=false())
    __table_args__ = (CheckConstraint("role IN ('admin','member','viewer')", name="user_role"),)


class Preference(TenantOwned, Base):
    __tablename__ = "preferences"
    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"))
    categories: Mapped[list] = mapped_column(JSON, default=list)      # ["Woman - Dress", ...] max 3
    competitors: Mapped[list] = mapped_column(JSON, default=list)     # ["Zara", "H&M"]
    inspirations: Mapped[list] = mapped_column(JSON, default=list)
    price_tier: Mapped[str] = mapped_column(String(30), default="High Street")


class LegacyProduct(Base):
    __tablename__ = "v1_products"
    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(255))
    brand: Mapped[str] = mapped_column(String(120))
    retailer: Mapped[str] = mapped_column(String(120), default="")
    category: Mapped[str] = mapped_column(String(120))                # "Woman - Accessories - Bag"
    price: Mapped[float] = mapped_column(Float)
    currency: Mapped[str] = mapped_column(String(8), default="USD")
    change_pct: Mapped[float] = mapped_column(Float, default=0.0)     # perf change since range start
    sales_rank: Mapped[int] = mapped_column(Integer, default=0)
    review_rank: Mapped[int] = mapped_column(Integer, default=0)
    launch_date: Mapped[str] = mapped_column(String(20), default="")
    attrs: Mapped[dict] = mapped_column(JSON, default=dict)           # colors, sizes, raw tags
    image_hue: Mapped[int] = mapped_column(Integer, default=0)        # placeholder art seed
    image_url: Mapped[str] = mapped_column(String(500), default="")   # R2 public URL when scraped
    feedback_cache: Mapped[dict] = mapped_column(JSON, default=dict)  # cached sentiment analysis
    feedback_hash: Mapped[str] = mapped_column(String(64), default="")  # hash of reviews at cache time

    # ── Phase A: structured fields captured from the source feed ──
    subcategory: Mapped[str] = mapped_column(String(120), default="")     # "Shoulder & Crossbody Bags"
    material: Mapped[str] = mapped_column(String(120), default="")        # "Leather"
    compare_at_price: Mapped[float] = mapped_column(Float, default=0.0)   # original/list price
    discount_pct: Mapped[float] = mapped_column(Float, default=0.0)       # 0 = full price
    total_variants: Mapped[int] = mapped_column(Integer, default=0)
    available_variants: Mapped[int] = mapped_column(Integer, default=0)
    sold_out_ratio: Mapped[float] = mapped_column(Float, default=0.0)     # 1.0 = fully sold out
    feed_position: Mapped[int] = mapped_column(Integer, default=0)        # brand's own merchandising rank

    # ── Phase B: AI enrichment (cached; only recomputed when unset) ──
    style: Mapped[str] = mapped_column(String(120), default="")           # "Hobo Bag", "Slip Dress"
    print_pattern: Mapped[str] = mapped_column(String(120), default="")   # "Leopard", "Solid", "Checks"
    color_family: Mapped[str] = mapped_column(String(40), default="")     # "Tangelo" -> "Orange"
    enriched: Mapped[int] = mapped_column(Integer, default=0)             # 1 = classified

    # ── Phase C: demand proxy ──
    demand_score: Mapped[float] = mapped_column(Float, default=0.0)       # 0-100 inferred demand

    prices: Mapped[list["PricePoint"]] = relationship(back_populates="product")
    reviews: Mapped[list["Review"]] = relationship(back_populates="product")


class PricePoint(Base):
    __tablename__ = "price_points"
    id: Mapped[int] = mapped_column(primary_key=True)
    product_id: Mapped[int] = mapped_column(ForeignKey("v1_products.id"))
    date: Mapped[str] = mapped_column(String(20))
    brand_price: Mapped[float] = mapped_column(Float)
    retailer_price: Mapped[float] = mapped_column(Float)
    promo: Mapped[str] = mapped_column(String(255), default="")
    sold_out_ratio: Mapped[float] = mapped_column(Float, default=0.0)  # tracked for demand trends
    product: Mapped[LegacyProduct] = relationship(back_populates="prices")


class Review(Base):
    __tablename__ = "reviews"
    id: Mapped[int] = mapped_column(primary_key=True)
    product_id: Mapped[int] = mapped_column(ForeignKey("v1_products.id"))
    text: Mapped[str] = mapped_column(Text)
    rating: Mapped[int] = mapped_column(Integer, default=5)
    product: Mapped[LegacyProduct] = relationship(back_populates="reviews")


class Collection(TenantOwned, Base):
    __tablename__ = "collections"
    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(120))
    owner_id: Mapped[int] = mapped_column(ForeignKey("users.id"))
    product_ids: Mapped[list] = mapped_column(JSON, default=list, server_default="[]")  # products (v2)
    v1_product_ids: Mapped[list | None] = mapped_column(JSON)         # v1_products, from before v2; not shown
    shared_with: Mapped[list] = mapped_column(JSON, default=list)     # user ids


class LegacyNewsletter(TenantOwned, Base):
    __tablename__ = "v1_newsletters"
    __table_args__ = (Index("uq_newsletter_owner", "tenant_id", "id", unique=True),)
    id: Mapped[int] = mapped_column(primary_key=True)
    brand: Mapped[str] = mapped_column(String(120))
    subject: Mapped[str] = mapped_column(String(255))
    kind: Mapped[str] = mapped_column(String(50))  # Sales Promotions | New Product | Editorial | Others
    received_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)
    body: Mapped[str] = mapped_column(Text, default="")
    read: Mapped[int] = mapped_column(Integer, default=0)  # 0 unread / 1 read


# Revision 0014 is used by the Core inbox writer. Keep its table in the schema
# metadata so Alembic never proposes dropping receipt history on autogenerate.
Table(
    "newsletter_receipts", Base.metadata,
    Column("tenant_id", Integer, primary_key=True),
    Column("receipt", String(64), primary_key=True),
    Column("newsletter_id", Integer, nullable=False),
    ForeignKeyConstraint(["tenant_id", "newsletter_id"], ["v1_newsletters.tenant_id", "v1_newsletters.id"],
                         ondelete="CASCADE"),
    Index("ix_newsletter_receipt_owner", "tenant_id", "newsletter_id"),
)


class ScrapeRun(Base):
    __tablename__ = "scrape_runs"
    id: Mapped[int] = mapped_column(primary_key=True)
    ran_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)
    mode: Mapped[str] = mapped_column(String(20), default="live")  # live | failed (legacy rows: demo-drift)
    items: Mapped[int] = mapped_column(Integer, default=0)


class TrendReport(TenantOwned, Base):
    __tablename__ = "trend_reports"
    id: Mapped[int] = mapped_column(primary_key=True)
    title: Mapped[str] = mapped_column(String(255))
    kind: Mapped[str] = mapped_column(String(30), default="industry")  # industry | social
    season: Mapped[str] = mapped_column(String(50), default="")
    summary: Mapped[str] = mapped_column(Text, default="")
    body: Mapped[str] = mapped_column(Text, default="")
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)


# v1 code imports these names. Once it is gone, delete the aliases and rename
# ProductV2 to Product.
Product = LegacyProduct
Newsletter = LegacyNewsletter


# ───────────────────────── v2: shared market data ─────────────────────────
# Every observed_on is the calendar date in UTC.

class Source(Base):
    __tablename__ = "sources"
    __table_args__ = (UniqueConstraint("canonical_url", name="uq_sources_canonical_url"),)
    id: Mapped[int] = mapped_column(primary_key=True)
    canonical_url: Mapped[str] = mapped_column(Text)
    platform: Mapped[str] = mapped_column(Text)              # shopify | html | ...
    currency: Mapped[str] = mapped_column(Text)              # ISO code as sold; no default, never assume USD
    status: Mapped[str] = mapped_column(Text, server_default="active")  # active | blocked | removed
    robots_txt_checked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    consecutive_failures: Mapped[int] = mapped_column(server_default="0")
    last_success: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    last_failure: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    blocked_since: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class DiscoveryCandidate(Base):
    __tablename__ = "discovery_candidates"
    __table_args__ = (
        UniqueConstraint("discovered_from", "vendor_key", name="uq_candidate_source_vendor"),
        CheckConstraint("status IN ('pending','probed','trackable','not_found')",
                        name="ck_candidate_status"),
    )
    id: Mapped[int] = mapped_column(primary_key=True)
    vendor_name: Mapped[str] = mapped_column(Text)
    vendor_key: Mapped[str] = mapped_column(Text)
    discovered_from: Mapped[int] = mapped_column(ForeignKey("sources.id", ondelete="CASCADE"))
    discovered_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    status: Mapped[str] = mapped_column(Text, server_default="pending", index=True)
    store_url: Mapped[str | None] = mapped_column(Text)
    reason: Mapped[str | None] = mapped_column(Text)


class Brand(Base):
    __tablename__ = "brands"
    __table_args__ = (UniqueConstraint("name", name="uq_brands_name"),)
    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(Text)
    discovered_from_vendor: Mapped[bool] = mapped_column(server_default=false())


class ProductV2(Base):
    __tablename__ = "products"
    __table_args__ = (UniqueConstraint("source_id", "external_id", name="uq_products_source_id_external_id"),)
    id: Mapped[int] = mapped_column(primary_key=True)
    source_id: Mapped[int] = mapped_column(ForeignKey("sources.id"))
    external_id: Mapped[str] = mapped_column(Text)           # Shopify product ID
    handle: Mapped[str | None] = mapped_column(Text)
    vendor: Mapped[str | None] = mapped_column(Text)         # brand from the feed, not source config
    title: Mapped[str] = mapped_column(Text)
    brand_id: Mapped[int | None] = mapped_column(ForeignKey("brands.id"), index=True)
    published_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))       # from the feed
    created_at_source: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))  # from the feed
    first_seen_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    last_seen_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    image_url: Mapped[str | None] = mapped_column(Text)
    raw_category: Mapped[str | None] = mapped_column(Text)   # from the feed; normalized_* only from enrichment
    normalized_category: Mapped[str | None] = mapped_column(Text)
    normalized_subcategory: Mapped[str | None] = mapped_column(Text)
    normalized_material: Mapped[str | None] = mapped_column(Text)
    normalized_color: Mapped[str | None] = mapped_column(Text)
    normalized_print: Mapped[str | None] = mapped_column(Text)
    enriched: Mapped[bool] = mapped_column(server_default=false())  # true only when enrichment_source = claude
    enrichment_source: Mapped[str | None] = mapped_column(Text)  # claude | keyword_fallback (retryable)
    enrichment_model: Mapped[str | None] = mapped_column(Text)
    enrichment_version: Mapped[int] = mapped_column(server_default="0")
    enrichment_inputs: Mapped[dict | None] = mapped_column(JSON)  # exactly what the normalized_* values were derived from


class Variant(Base):
    __tablename__ = "variants"
    __table_args__ = (UniqueConstraint("product_id", "external_id", name="uq_variants_product_id_external_id"),)
    id: Mapped[int] = mapped_column(primary_key=True)
    product_id: Mapped[int] = mapped_column(ForeignKey("products.id"))
    external_id: Mapped[str] = mapped_column(Text)           # Shopify variant ID
    size: Mapped[str | None] = mapped_column(Text)
    color: Mapped[str | None] = mapped_column(Text)
    sku: Mapped[str | None] = mapped_column(Text)
    first_seen_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    last_seen_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))


class SourceRun(Base):
    """One row per source per UTC day; a same-day retry updates it.

    A run that found nothing is a failure (complete=false, status='failed'), which the
    check constraints back up. A retry must not downgrade a row that is already complete:
    that day's snapshots share this row, so its `complete` flag is the only record that
    they came from a complete run."""
    __tablename__ = "source_runs"
    __table_args__ = (
        UniqueConstraint("source_id", "observed_on", name="uq_source_runs_source_id_observed_on"),
        CheckConstraint("status <> 'success' OR items_found > 0", name="ck_source_runs_success_has_items"),
        CheckConstraint("NOT complete OR status = 'success'", name="ck_source_runs_complete_is_success"),
    )
    id: Mapped[int] = mapped_column(primary_key=True)
    source_id: Mapped[int] = mapped_column(ForeignKey("sources.id"))
    observed_on: Mapped[date]
    started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    status: Mapped[str] = mapped_column(Text)                # success | partial | failed
    pages_fetched: Mapped[int] = mapped_column(server_default="0")
    items_found: Mapped[int] = mapped_column(server_default="0")
    items_upserted: Mapped[int] = mapped_column(server_default="0")
    complete: Mapped[bool] = mapped_column(server_default=false())  # every page fetched, and items found
    error_message: Mapped[str | None] = mapped_column(Text)


class VariantSnapshot(Base):
    """Daily grain. On (variant_id, observed_on) conflict, UPDATE: a later complete run
    replaces the row, but a partial run must never overwrite a complete one. The
    collector enforces that; the database does not."""
    __tablename__ = "variant_snapshots"
    __table_args__ = (
        UniqueConstraint("variant_id", "observed_on", name="uq_variant_snapshots_variant_id_observed_on"),
    )
    id: Mapped[int] = mapped_column(primary_key=True)
    variant_id: Mapped[int] = mapped_column(ForeignKey("variants.id"))
    run_id: Mapped[int] = mapped_column(ForeignKey("source_runs.id"), index=True)
    observed_on: Mapped[date]
    available: Mapped[bool]
    price: Mapped[Decimal] = mapped_column(Numeric(10, 2))   # in sources.currency
    compare_at_price: Mapped[Decimal | None] = mapped_column(Numeric(10, 2))
    feed_position: Mapped[int | None]


class RawFeedArchive(Base):
    __tablename__ = "raw_feed_archive"
    id: Mapped[int] = mapped_column(primary_key=True)
    source_id: Mapped[int] = mapped_column(ForeignKey("sources.id"))
    observed_on: Mapped[date]
    response_body: Mapped[bytes] = mapped_column(LargeBinary)  # compressed JSON
    pages: Mapped[int | None]
    bytes_raw: Mapped[int | None]
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


# ───────────────────────── v2: tenant configuration ─────────────────────────

class Watchlist(TenantOwned, Base):
    __tablename__ = "watchlists"
    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(120), server_default="My watchlist")
    active: Mapped[bool] = mapped_column(server_default=true())


class WatchlistSource(Base):
    """Has no tenant_id: always reach it through Watchlist."""
    __tablename__ = "watchlist_sources"
    watchlist_id: Mapped[int] = mapped_column(ForeignKey("watchlists.id"), primary_key=True)
    source_id: Mapped[int] = mapped_column(ForeignKey("sources.id"), primary_key=True)


class ConnectedStore(TenantOwned, Base):
    __tablename__ = "connected_stores"
    __table_args__ = (UniqueConstraint("tenant_id"),)
    id: Mapped[int] = mapped_column(primary_key=True)
    shop_domain: Mapped[str] = mapped_column(Text)
    access_token_encrypted: Mapped[bytes] = mapped_column(LargeBinary, deferred=True)
    scopes: Mapped[str] = mapped_column(Text)
    installed_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    status: Mapped[str] = mapped_column(Text, server_default="pending")
    last_synced_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    calibration: Mapped[dict | None] = mapped_column(JSON)


class OwnSale(TenantOwned, Base):
    __tablename__ = "own_sales"
    __table_args__ = (UniqueConstraint("tenant_id", "line_item_id"),)
    id: Mapped[int] = mapped_column(primary_key=True)
    line_item_id: Mapped[str] = mapped_column(Text)
    product_external_id: Mapped[str] = mapped_column(Text)
    variant_external_id: Mapped[str] = mapped_column(Text)
    quantity: Mapped[int]
    revenue: Mapped[Decimal] = mapped_column(Numeric(18, 4))
    ordered_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))


# ───────────────────────── v2: trend agent ─────────────────────────

class TrendReportV2(TenantOwned, Base):
    """One generation job and the report it produced."""
    __tablename__ = "trend_reports_v2"
    __table_args__ = (
        CheckConstraint("status IN ('queued','running','complete','failed')", name="ck_trend_reports_v2_status"),
    )
    id: Mapped[int] = mapped_column(primary_key=True)
    status: Mapped[str] = mapped_column(Text, server_default="queued")
    progress: Mapped[str] = mapped_column(Text, server_default="")
    model: Mapped[str | None] = mapped_column(Text)          # null: written by rules, not a model
    content: Mapped[dict | None] = mapped_column(JSON)       # rendered text with citations
    tool_calls: Mapped[list | None] = mapped_column(JSON)    # every tool result: the evidence
    tokens_used: Mapped[int] = mapped_column(server_default="0")
    cost: Mapped[Decimal] = mapped_column(Numeric(12, 6), server_default="0")  # USD
    error: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class LlmCall(Base):
    """Append-only log of model calls. Not TenantOwned: enrichment runs for no tenant."""
    __tablename__ = "llm_calls"
    id: Mapped[int] = mapped_column(primary_key=True)
    tenant_id: Mapped[int | None] = mapped_column(ForeignKey("tenants.id"))
    report_id: Mapped[int | None] = mapped_column(ForeignKey("trend_reports_v2.id"))
    purpose: Mapped[str] = mapped_column(Text)
    model: Mapped[str] = mapped_column(Text)
    input_tokens: Mapped[int] = mapped_column(server_default="0")        # excluding cached ones
    cache_read_tokens: Mapped[int] = mapped_column(server_default="0")
    cache_write_tokens: Mapped[int] = mapped_column(server_default="0")
    output_tokens: Mapped[int] = mapped_column(server_default="0")
    cost: Mapped[Decimal] = mapped_column(Numeric(12, 6))                # USD
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), index=True)


class TextEmbedding(TenantOwned, Base):
    """Search index over the tenant's newsletters and reports, filled when first searched."""
    __tablename__ = "text_embeddings"
    __table_args__ = (UniqueConstraint("tenant_id", "kind", "ref_id", name="uq_text_embeddings_tenant_id_kind_ref_id"),)
    id: Mapped[int] = mapped_column(primary_key=True)
    kind: Mapped[str] = mapped_column(Text)                  # newsletter | report
    ref_id: Mapped[int]
    model: Mapped[str] = mapped_column(Text)                 # vectors of different models do not compare
    vector: Mapped[list] = mapped_column(JSON)


class BenchmarkUpload(TenantOwned, Base):
    __tablename__ = "benchmark_uploads"
    __table_args__ = (UniqueConstraint("tenant_id", "id"),)
    id: Mapped[int] = mapped_column(primary_key=True)
    uploaded_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    filename: Mapped[str] = mapped_column(String(255))
    row_count: Mapped[int]
    status: Mapped[str] = mapped_column(String(20))


class BenchmarkData(TenantOwned, Base):
    __tablename__ = "benchmark_data"
    __table_args__ = (ForeignKeyConstraint(
        ["tenant_id", "upload_id"], ["benchmark_uploads.tenant_id", "benchmark_uploads.id"],
        ondelete="CASCADE"),)
    id: Mapped[int] = mapped_column(primary_key=True)
    upload_id: Mapped[int] = mapped_column(index=True)
    product_name: Mapped[str] = mapped_column(String(255))
    sku: Mapped[str] = mapped_column(String(120))
    quantity: Mapped[int]
    revenue: Mapped[Decimal] = mapped_column(Numeric(14, 2))
    date: Mapped[date]


class PlanningEvent(TenantOwned, Base):
    __tablename__ = "planning_events"
    tenant_id: Mapped[int] = mapped_column(ForeignKey("tenants.id", ondelete="CASCADE"), primary_key=True)
    mode: Mapped[str] = mapped_column(String(8), primary_key=True)
    revision: Mapped[int] = mapped_column(primary_key=True)
    kind: Mapped[str] = mapped_column(String(16))
    payload: Mapped[dict] = mapped_column(JSON)
