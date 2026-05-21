from __future__ import annotations

import math
import re
from dataclasses import dataclass


_PAINT_KEYWORDS = (
    "сколько краски",
    "объем краски",
    "объём краски",
    "расход краски",
    "литров краски",
    "банок краски",
)

_PRICE_KEYWORDS = (
    "цена",
    "цену",
    "цены",
    "ценник",
    "стоимость",
    "стоит",
    "стоят",
    "сколько стоит",
    "сколько стоят",
    "прайс",
)


@dataclass(frozen=True)
class PaintCalculation:
    answer: str
    awaiting_area: bool = False


def maybe_calculate_paint(question: str) -> PaintCalculation | None:
    normalized = question.lower().replace(",", ".")
    if not _is_paint_request(normalized):
        return None
    return _calculate_from_normalized_text(normalized)


def maybe_calculate_paint_followup(question: str) -> PaintCalculation | None:
    normalized = question.lower().replace(",", ".")
    area = _extract_area(normalized, allow_bare_number=True)
    if area is None:
        return None
    return _calculate_from_normalized_text(normalized, area=area)


def _is_paint_request(normalized: str) -> bool:
    if any(keyword in normalized for keyword in _PRICE_KEYWORDS):
        return False

    return (
        "краск" in normalized
        or "покрас" in normalized
        or any(keyword in normalized for keyword in _PAINT_KEYWORDS)
    )


def _calculate_from_normalized_text(
    normalized: str,
    *,
    area: float | None = None,
) -> PaintCalculation:
    if area is None:
        area = _extract_area(normalized)
    coats = _extract_coats(normalized) or 2
    tool, loss_factor = _extract_tool(normalized)
    coverage = _extract_coverage(normalized) or 10.0

    if area is None:
        return PaintCalculation(
            answer=(
                "Могу рассчитать объем краски, но нужна площадь покраски в м². "
                "Напишите, например: «рассчитай краску на 42 м2 валиком в 2 слоя». "
                "Если не указать параметры, я считаю по базовой формуле: 2 слоя, валик, "
                "средний расход 1 л на 10 м² на слой."
            ),
            awaiting_area=True,
        )

    liters = area * coats / coverage * loss_factor
    recommended_liters = math.ceil(liters * 10) / 10
    cans = _suggest_cans(recommended_liters)

    return PaintCalculation(
        answer=(
            f"Расчет ориентировочный.\n\n"
            f"Площадь: {area:g} м²\n"
            f"Слоев: {coats}\n"
            f"Инструмент: {tool}\n"
            f"Принятый расход: 1 л на {coverage:g} м² на 1 слой\n"
            f"Коэффициент запаса/потерь: {loss_factor:.2f}\n\n"
            f"Формула: площадь × слои / расход × коэффициент.\n"
            f"Итого: {area:g} × {coats} / {coverage:g} × {loss_factor:.2f} = {liters:.2f} л.\n\n"
            f"Рекомендую взять примерно {recommended_liters:g} л. "
            f"По банкам: {cans}.\n\n"
            f"Если на выбранной краске указан другой расход, пересчитать нужно по нему: "
            f"у разных красок укрывистость отличается."
        ),
        awaiting_area=False,
    )


def _extract_area(text: str, *, allow_bare_number: bool = False) -> float | None:
    patterns = [
        r"(\d+(?:\.\d+)?)\s*(?:м2|м²|кв\.?\s*м|квадрат)",
        r"площад[ьяи]\s*(\d+(?:\.\d+)?)",
        r"на\s*(\d+(?:\.\d+)?)\s*(?:м|кв)",
    ]
    for pattern in patterns:
        match = re.search(pattern, text)
        if match:
            return float(match.group(1))

    size_match = re.search(r"(\d+(?:\.\d+)?)\s*[xх*]\s*(\d+(?:\.\d+)?)", text)
    if size_match:
        return float(size_match.group(1)) * float(size_match.group(2))

    if allow_bare_number:
        number_match = re.fullmatch(r"\s*(?:на\s*)?(\d+(?:\.\d+)?)\s*(?:м|метр(?:ов|а)?)?\s*", text)
        if number_match:
            return float(number_match.group(1))
    return None


def _extract_coats(text: str) -> int | None:
    match = re.search(r"(\d+)\s*(?:слоя|слой|слоев|сло[яе]в)", text)
    if match:
        return max(1, int(match.group(1)))
    if "один слой" in text:
        return 1
    if "два слоя" in text:
        return 2
    return None


def _extract_tool(text: str) -> tuple[str, float]:
    if "краскопульт" in text or "пульверизатор" in text or "распыл" in text:
        return ("краскопульт", 1.20)
    if "кист" in text:
        return ("кисть", 1.10)
    if "валик" in text or "валиком" in text:
        return ("валик", 1.05)
    return ("валик по умолчанию", 1.05)


def _extract_coverage(text: str) -> float | None:
    match = re.search(r"(\d+(?:\.\d+)?)\s*(?:м2|м²|кв\.?\s*м)\s*/\s*л", text)
    if match:
        return float(match.group(1))
    match = re.search(r"1\s*л\s*(?:на|/)\s*(\d+(?:\.\d+)?)\s*(?:м2|м²|кв)", text)
    if match:
        return float(match.group(1))
    match = re.search(r"расход\s*(\d+(?:\.\d+)?)\s*л\s*/\s*(?:м2|м²|кв)", text)
    if match:
        liters_per_meter = float(match.group(1))
        if liters_per_meter > 0:
            return 1 / liters_per_meter
    match = re.search(r"расход\s*(\d+(?:\.\d+)?)\s*мл\s*/\s*(?:м2|м²|кв)", text)
    if match:
        milliliters_per_meter = float(match.group(1))
        if milliliters_per_meter > 0:
            return 1000 / milliliters_per_meter
    return None


def _suggest_cans(liters: float) -> str:
    sizes = [9.0, 5.0, 2.5, 1.0]
    best_total: float | None = None
    best_counts: tuple[int, int, int, int] | None = None

    max_liters = max(30, math.ceil(liters + max(sizes)))
    for count_9 in range(max_liters // 9 + 2):
        for count_5 in range(max_liters // 5 + 2):
            for count_25 in range(max_liters * 2 // 5 + 2):
                for count_1 in range(max_liters + 2):
                    counts = (count_9, count_5, count_25, count_1)
                    total = sum(count * size for count, size in zip(counts, sizes))
                    if total < liters:
                        continue
                    if best_total is None or total < best_total or (
                        total == best_total and sum(counts) < sum(best_counts or counts)
                    ):
                        best_total = total
                        best_counts = counts

    if best_counts is None:
        return "1 × 1 л"

    result = [
        f"{count} × {size:g} л"
        for count, size in zip(best_counts, sizes)
        if count
    ]
    return ", ".join(result) if result else "1 × 1 л"
