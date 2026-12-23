from datetime import datetime

from sqlalchemy import JSON, DateTime, Float, ForeignKey, Integer, String, Text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from db import Base


class User(Base):
    __tablename__ = "users"
    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(120))
    email: Mapped[str] = mapped_column(String(255), unique=True)
    role: Mapped[str] = mapped_column(String(20), default="member")  # admin | member


class Preference(Base):
    __tablename__ = "preferences"
    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"))
    categories: Mapped[list] = mapped_column(JSON, default=list)      # ["Woman - Dress", ...] max 3
    competitors: Mapped[list] = mapped_column(JSON, default=list)     # ["Zara", "H&M"]
    inspirations: Mapped[list] = mapped_column(JSON, default=list)
    price_tier: Mapped[str] = mapped_column(String(30), default="High Street")


class Product(Base):
    __tablename__ = "products"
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
    product_id: Mapped[int] = mapped_column(ForeignKey("products.id"))
    date: Mapped[str] = mapped_column(String(20))
    brand_price: Mapped[float] = mapped_column(Float)
    retailer_price: Mapped[float] = mapped_column(Float)
    promo: Mapped[str] = mapped_column(String(255), default="")
    sold_out_ratio: Mapped[float] = mapped_column(Float, default=0.0)  # tracked for demand trends
    product: Mapped[Product] = relationship(back_populates="prices")


class Review(Base):
    __tablename__ = "reviews"
    id: Mapped[int] = mapped_column(primary_key=True)
    product_id: Mapped[int] = mapped_column(ForeignKey("products.id"))
    text: Mapped[str] = mapped_column(Text)
    rating: Mapped[int] = mapped_column(Integer, default=5)
    product: Mapped[Product] = relationship(back_populates="reviews")


class Collection(Base):
    __tablename__ = "collections"
    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(120))
    owner_id: Mapped[int] = mapped_column(ForeignKey("users.id"))
    product_ids: Mapped[list] = mapped_column(JSON, default=list)
    shared_with: Mapped[list] = mapped_column(JSON, default=list)     # user ids


class Newsletter(Base):
    __tablename__ = "newsletters"
    id: Mapped[int] = mapped_column(primary_key=True)
    brand: Mapped[str] = mapped_column(String(120))
    subject: Mapped[str] = mapped_column(String(255))
    kind: Mapped[str] = mapped_column(String(50))  # Sales Promotions | New Product | Editorial | Others
    received_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)
    body: Mapped[str] = mapped_column(Text, default="")
    read: Mapped[int] = mapped_column(Integer, default=0)  # 0 unread / 1 read


class ScrapeRun(Base):
    __tablename__ = "scrape_runs"
    id: Mapped[int] = mapped_column(primary_key=True)
    ran_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)
    mode: Mapped[str] = mapped_column(String(20), default="live")  # live | failed (legacy rows: demo-drift)
    items: Mapped[int] = mapped_column(Integer, default=0)


class TrendReport(Base):
    __tablename__ = "trend_reports"
    id: Mapped[int] = mapped_column(primary_key=True)
    title: Mapped[str] = mapped_column(String(255))
    kind: Mapped[str] = mapped_column(String(30), default="industry")  # industry | social
    season: Mapped[str] = mapped_column(String(50), default="")
    summary: Mapped[str] = mapped_column(Text, default="")
    body: Mapped[str] = mapped_column(Text, default="")
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)
