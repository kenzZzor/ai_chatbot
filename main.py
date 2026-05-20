from __future__ import annotations

from ai.llm import answer_question
from ingest.startup import refresh_knowledge_base_from_env


def main() -> None:
    refreshed_pages = refresh_knowledge_base_from_env()
    if refreshed_pages is not None:
        print(f"База знаний обновлена с сайта. Страниц: {refreshed_pages}")

    question = input("Вопрос: ").strip()
    answer, sources = answer_question(question)

    print("\nОтвет:")
    print(answer)

    if sources:
        print("\nНайденные фрагменты:")
        for index, source in enumerate(sources, start=1):
            print(f"{index}. score={source.score:.4f} | {source.text}")


if __name__ == "__main__":
    main()
