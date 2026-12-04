"""
Copy files that still live on local disk into Cloudflare R2.

Run from backend/ with the R2_* variables set (and DATABASE_URL pointing at
the database whose documents you want to move):

    python scripts/migrate_uploads_to_r2.py            # dry run: report only
    python scripts/migrate_uploads_to_r2.py --apply    # upload + update rows

For every document whose storage_path is a local path:
  * file present  -> uploaded to R2, storage_path rewritten to r2://<filename>
  * file missing  -> left untouched and listed (its bytes are already gone,
                     e.g. wiped by an earlier Render redeploy)

Safe to re-run: rows already on R2 are skipped. Local files are not deleted.
"""
import argparse
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from app.core.database import SessionLocal
from app.models.document import Document
from app.services import file_storage


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--apply", action="store_true", help="Actually upload and update rows")
    args = parser.parse_args()

    if not file_storage.r2_enabled():
        print("R2 is not configured. Set R2_ACCOUNT_ID, R2_ACCESS_KEY_ID, R2_SECRET_ACCESS_KEY and R2_BUCKET.")
        return 1

    db = SessionLocal()
    moved = 0
    missing = []
    try:
        docs = (
            db.query(Document)
            .filter(~Document.storage_path.startswith(file_storage.R2_PREFIX))
            .all()
        )
        print(f"{len(docs)} document(s) still point at local disk.")
        for doc in docs:
            if not doc.storage_path or not os.path.exists(doc.storage_path):
                missing.append(doc)
                continue
            if not args.apply:
                moved += 1
                continue
            with open(doc.storage_path, "rb") as f:
                data = f.read()
            doc.storage_path = file_storage.save_bytes(data, doc.filename, doc.mime_type)
            db.commit()
            moved += 1
            print(f"  uploaded {doc.id} ({doc.original_filename})")
    finally:
        db.close()

    verb = "Uploaded" if args.apply else "Would upload"
    print(f"{verb} {moved} file(s).")
    if missing:
        print(f"{len(missing)} file(s) are missing on disk and cannot be recovered:")
        for doc in missing:
            print(f"  {doc.id}  source={doc.source}  name={doc.original_filename!r}")
    if not args.apply and moved:
        print("Dry run only. Re-run with --apply to upload.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
