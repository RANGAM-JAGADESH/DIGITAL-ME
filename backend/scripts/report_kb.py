"""Print safe row counts for the Digital Me knowledge base after a refresh."""
from app.db import get_conn


def main():
    with get_conn() as conn:
        document_rows = conn.execute(
            "select source, count(*) from documents group by source order by source"
        ).fetchall()
        answer_count = conn.execute("select count(*) from answers").fetchone()[0]
        faq_count = conn.execute(
            "select count(*) from answers where faq_number is not null"
        ).fetchone()[0]
        suggested_count = conn.execute(
            "select count(*) from answers where is_suggested"
        ).fetchone()[0]
        variant_count = conn.execute("select count(*) from answer_variants").fetchone()[0]

    print("Knowledge base record counts")
    print("-----------------------------")
    for source, count in document_rows:
        print(f"documents[{source}]: {count}")
    print(f"documents_total: {sum(row[1] for row in document_rows)}")
    print(f"saved_answers_total: {answer_count}")
    print(f"faq_answers: {faq_count}")
    print(f"suggested_answers: {suggested_count}")
    print(f"answer_variants: {variant_count}")


if __name__ == "__main__":
    main()
