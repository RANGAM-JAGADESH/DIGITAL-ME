"""Pre-generate short answers for every FAQ question and store them for instant matching.

Usage (from the backend folder, venv active):
    python -m scripts.seed_answers              # all FAQ questions
    python -m scripts.seed_answers --only-new   # skip ones already saved
    python -m scripts.seed_answers --limit 5    # quick test run
"""
import argparse
import email.utils
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

from app.db import get_conn
from app.llm import generate
from app.paraphrase import paraphrases
from app.rag import embed, faq_items, retrieve

DATA_DIR = Path(__file__).resolve().parents[2] / "data"
# FAQ numbers shown as suggested-question buttons on the website
SUGGESTED = {1, 2, 4, 6, 15, 23, 34, 35}


def _is_retryable(exc: Exception) -> bool:
    """Retry rate limits, server errors and connection failures, not invalid requests/models."""
    status = getattr(exc, "status_code", None)
    if status is None:
        return True
    return status == 429 or status >= 500


def _retry_delay(exc: Exception, attempt: int) -> int:
    """Honor Groq's Retry-After value; otherwise use capped exponential backoff."""
    response = getattr(exc, "response", None)
    headers = getattr(response, "headers", {}) or {}
    retry_after = headers.get("retry-after") or headers.get("Retry-After")
    if retry_after:
        try:
            return max(1, int(float(retry_after)))
        except (TypeError, ValueError):
            try:
                retry_at = email.utils.parsedate_to_datetime(retry_after)
                if retry_at.tzinfo is None:
                    retry_at = retry_at.replace(tzinfo=timezone.utc)
                return max(1, int((retry_at - datetime.now(timezone.utc)).total_seconds()))
            except (TypeError, ValueError, OverflowError):
                pass

    status = getattr(exc, "status_code", None)
    if status == 429:
        return min(300, 15 * (2 ** attempt))
    return min(60, 6 * (attempt + 1))


def _call_with_retries(fn, label: str, attempts: int = 5):
    """Run one Groq operation with patient retries for transient API failures."""
    for attempt in range(attempts):
        try:
            result = fn()
            # Small spacing between successful Groq calls helps avoid burst limits.
            time.sleep(2.5)
            return result
        except Exception as exc:
            if not _is_retryable(exc) or attempt == attempts - 1:
                print(
                    f"{label} failed ({type(exc).__name__}, "
                    f"status={getattr(exc, 'status_code', 'unknown')})"
                )
                return None
            wait = _retry_delay(exc, attempt)
            print(f"  retry {label} in {wait}s ({type(exc).__name__})")
            time.sleep(wait)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--limit", type=int, default=0)
    parser.add_argument("--only-new", action="store_true")
    parser.add_argument("--only", default="", help="comma-separated FAQ numbers, e.g. 13,14,25")
    args = parser.parse_args()

    items = faq_items((DATA_DIR / "faq.txt").read_text(encoding="utf-8"))
    if args.limit:
        items = items[: args.limit]
    if args.only:
        wanted = {int(x) for x in args.only.split(",") if x.strip()}
        items = [i for i in items if i[0] in wanted]

    with get_conn() as conn:
        existing = {
            r[0]: (r[1], r[2], r[3])
            for r in conn.execute(
                """
                select a.faq_number, a.id, a.answer_text, a.emotion
                from answers a
                where a.faq_number is not null
                """
            ).fetchall()
        }
        complete = {
            r[0]
            for r in conn.execute(
                """
                select distinct a.faq_number
                from answers a
                join answer_variants v on v.answer_id = a.id
                where a.faq_number is not null
                """
            ).fetchall()
        }
        saved = 0
        skipped = 0
        for num, question, _ in items:
            if args.only_new and num in complete:
                print(f"Q{num}: already complete, skipping")
                continue

            # If an answer was saved but paraphrase generation was interrupted,
            # reuse it and finish its variants instead of calling Groq again.
            if args.only_new and num in existing:
                answer_id, answer_text, emotion = existing[num]
                result = {"answer": answer_text, "emotion": emotion}
            else:
                result = _call_with_retries(
                    lambda: generate(question, retrieve(question)),
                    f"Q{num} answer",
                )
                if not result or not result["answer"]:
                    skipped += 1
                    print(f"Q{num}: skipped (no answer)")
                    continue

                vec = embed([question])[0]
                row = conn.execute(
                    """
                    insert into answers
                      (faq_number, question, answer_text, emotion, embedding, is_suggested)
                    values (%s, %s, %s, %s, %s, %s)
                    on conflict (faq_number) do update set
                      question = excluded.question,
                      answer_text = excluded.answer_text,
                      emotion = excluded.emotion,
                      embedding = excluded.embedding,
                      is_suggested = excluded.is_suggested,
                      audio_url = null,
                      video_url = null
                    returning id
                    """,
                    (num, question, result["answer"], result["emotion"], vec, num in SUGGESTED),
                ).fetchone()
                answer_id = row[0]

            # alternative phrasings, so visitors' wording still matches this saved answer
            variants = _call_with_retries(
                lambda: paraphrases(question),
                f"Q{num} paraphrases",
            ) or []
            texts = [question] + variants
            conn.execute("delete from answer_variants where answer_id = %s", (answer_id,))
            for text, v in zip(texts, embed(texts)):
                conn.execute(
                    "insert into answer_variants (answer_id, question, embedding) values (%s, %s, %s)",
                    (answer_id, text, v),
                )
            saved += 1
            print(f"Q{num}: {question}\n   [{result['emotion']}] {result['answer']}")
            print(f"   + {len(variants)} paraphrases: {variants}\n")
        print(f"done, {saved} answers saved, {skipped} skipped")
        if skipped:
            sys.exit(1)


if __name__ == "__main__":
    main()
