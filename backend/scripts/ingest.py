from pathlib import Path

from app.db import get_conn
from app.rag import chunk_document, embed

DATA_DIR = Path(__file__).resolve().parents[2] / "data"
# portfolio.txt is the primary public source; the other files provide supporting detail.
FILES = ["portfolio.txt", "resume.txt", "faq.txt", "profile_extra.txt", "tripmate_technical.txt", "projects_technical.txt"]


def main():
    total = 0
    with get_conn() as conn:
        for name in FILES:
            path = DATA_DIR / name
            if not path.exists():
                print(f"skip {name} (not found; existing rows are left untouched)")
                continue

            chunks = chunk_document(name, path.read_text(encoding="utf-8"))
            vectors = embed(chunks)

            # Replace only this source, atomically. If embedding fails, the old source remains.
            with conn.transaction():
                conn.execute("delete from documents where source = %s", (name,))
                for i, (chunk, vec) in enumerate(zip(chunks, vectors)):
                    conn.execute(
                        "insert into documents (source, chunk_index, content, embedding) "
                        "values (%s, %s, %s, %s)",
                        (name, i, chunk, vec),
                    )

            total += len(chunks)
            print(f"{name}: {len(chunks)} chunks refreshed")

    print(f"done, {total} chunks stored across {len(FILES)} configured sources")


if __name__ == "__main__":
    main()
