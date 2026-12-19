"""Reviewed import of the preview's LSW records (D-APP-63). See app/services/lsw_transfer_service.py for the rules.

  python -m app.scripts.lsw_import plan  <store.json> [--with-proposed] [--out plan.md]
      Reads the file and this database (DATABASE_URL); writes nothing; prints (and optionally saves) the plan to review.
  python -m app.scripts.lsw_import apply <store.json> --sha256 <from the plan> --approved-by "<name>" [--with-proposed]
      Writes the records in one transaction, only for the reviewed file, and records the import. Run on production only
      with the owner's authorization, after a verified backup.

Prints counts and usernames only: never the text of anyone's suggestions.
"""
import argparse
import os
import sys

sys.path.insert(0, os.getcwd())


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="lsw_import")
    ap.add_argument("step", choices=("plan", "apply"))
    ap.add_argument("file")
    ap.add_argument("--with-proposed", action="store_true")
    ap.add_argument("--sha256", default="")
    ap.add_argument("--approved-by", default="")
    ap.add_argument("--out", default="")
    a = ap.parse_args(argv)
    import app.models  # noqa: F401
    from app.database import SessionLocal
    from app.services import lsw_transfer_service as t
    raw = open(a.file, "rb").read()
    db = SessionLocal()
    try:
        if a.step == "plan":
            p = t.plan(db, raw, a.with_proposed)
            text = t.report(p, os.path.basename(a.file))
            print(text)
            if a.out:
                fd = os.open(a.out, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
                with os.fdopen(fd, "w") as f:
                    f.write(text + "\n")
            return 0 if p.ok else 2
        counts = t.apply(db, raw, a.sha256, a.approved_by, os.path.basename(a.file), a.with_proposed)
        db.commit()
        print("imported: " + ", ".join(f"{k} {v}" for k, v in counts.items() if not isinstance(v, dict)))
        if counts.get("renumbered"):
            print(f"renumbered: {len(counts['renumbered'])}")
        return 0
    except t.TransferError as e:
        db.rollback()
        print(f"REFUSED: {e}")
        return 1
    finally:
        db.close()


if __name__ == "__main__":
    sys.exit(main())
