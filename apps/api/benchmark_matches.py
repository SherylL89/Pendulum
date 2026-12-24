"""Offline ranking benchmark. Run from apps/api with b649e65 available locally."""
from datetime import datetime, timezone
from pathlib import Path
from statistics import median
from subprocess import check_output
from tempfile import TemporaryDirectory
from time import perf_counter
import os
import sys

COUNT = 20273


def seed(db, size=COUNT, stores=14):
    """A late best hit and mixed eligible catalog. Each listing has one size."""
    from models import (ProductV2, Source, SourceRun, Tenant, Variant, VariantSnapshot,
                        Watchlist, WatchlistSource)
    now = datetime.now(timezone.utc)
    tenant = Tenant()
    db.add(tenant)
    db.flush()
    db.info["tenant_id"] = tenant.id
    watch = Watchlist(tenant_id=tenant.id)
    db.add(watch)
    db.flush()
    markets = []
    for i in range(stores):
        source = Source(canonical_url=f"https://store{i}.test", platform="shopify", currency="USD")
        db.add(source)
        db.flush()
        run = SourceRun(source_id=source.id, observed_on=now.date(), started_at=now, completed_at=now,
                        items_found=1 if not i else len(range(i, size, stores - 1)),
                        complete=True, status="success")
        db.add_all([run, WatchlistSource(watchlist_id=watch.id, source_id=source.id)])
        db.flush()
        markets.append((source.id, run.id))
    styles = ["Linen midi dress", "Black midi dress", "Cotton mini dress", "Silk gown",
              "Tweed jacket", "Blue straight jeans", "Satin skirt", "Pleated trousers"]
    for start in range(1, size + 1, 500):
        products, variants, snapshots = [], [], []
        for i in range(start, min(size + 1, start + 500)):
            source, run = markets[0 if i == 1 else 1 + (i - 2) % (stores - 1)]
            title = "Black linen midi wrap dress" if i in (1, size) else styles[i % len(styles)]
            products.append(dict(id=i, source_id=source, external_id=str(i), title=f"{title} {i}",
                                 vendor=f"Brand {source}", first_seen_at=now, last_seen_at=now))
            variants.append(dict(id=i, product_id=i, external_id=str(i), size="S",
                                 first_seen_at=now, last_seen_at=now))
            snapshots.append(dict(variant_id=i, run_id=run, observed_on=now.date(),
                                  price=100, available=i % 17 != 0 or i == size))
        for model, rows in ((ProductV2, products), (Variant, variants), (VariantSnapshot, snapshots)):
            db.execute(model.__table__.insert(), rows)
    tid = tenant.id
    db.commit()
    return tid


def main():
    os.environ["DATABASE_URL"] = "sqlite:///:memory:"
    from db import Base, SessionLocal, engine
    import fashion_matching as current
    Base.metadata.create_all(engine)
    with TemporaryDirectory() as tmp, SessionLocal() as db:
        for name in ("fashion_rules", "fashion_matching"):
            code = check_output(["git", "show", f"b649e65:apps/api/{name}.py"], text=True)
            Path(tmp, "old_" + name + ".py").write_text(code.replace("from fashion_rules import", "from old_fashion_rules import"))
        Path(tmp, "fashion_data").symlink_to(Path(__file__).resolve().parent / "fashion_data")
        sys.path.insert(0, tmp)
        import old_fashion_matching as baseline
        tenant = seed(db)
        for name, module in (("b649e65", baseline), ("global", current)):
            times = []
            for _ in range(11):
                start = perf_counter()
                result = module.matches(1, 0, tenant, db)
                times.append((perf_counter() - start) * 1000)
            winner = result["matches"][0]["id"]
            assert (winner == COUNT) == (module is current)
            print(f"{name}: cold {times[0]:.1f} ms, warm median {median(times[1:]):.1f} ms, "
                  f"checked {result['checked']}, first ID {winner}")


if __name__ == "__main__":
    main()
