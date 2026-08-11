from __future__ import annotations

import asyncio
import logging
import re
from dataclasses import dataclass, field
from io import BytesIO

from aiogram import Bot, Dispatcher, F, Router
from aiogram.client.default import DefaultBotProperties
from aiogram.enums import ParseMode
from aiogram.filters import Command, CommandStart
from aiogram.types import (
    BufferedInputFile,
    CallbackQuery,
    InlineKeyboardButton,
    InlineKeyboardMarkup,
    Message,
)
from PIL import Image, UnidentifiedImageError

from app.catalog import load_catalog_for_size
from app.color_analysis import analyze_palette
from app.config import get_settings
from app.recommender import recommend_frames
from app.renderer import render_preview
from app.vision import VisionUnavailable, analyze_artwork

router = Router()
logger = logging.getLogger(__name__)
pending_images: dict[int, bytes] = {}
pending_dimensions: dict[int, tuple[float, float]] = {}
pending_custom_size: set[int] = set()


@dataclass
class RecommendationSession:
    image: bytes
    dimensions: tuple[float, float]
    style: str
    shown_ids: set[str] = field(default_factory=set)


recommendation_sessions: dict[int, RecommendationSession] = {}

STYLE_LABELS = {
    "auto": "✨ Автоподбор",
    "minimal": "◻️ Минимализм",
    "classic": "🏛 Классика",
    "accent": "🎨 Акцентный",
}


def style_keyboard() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(text="✨ Автоподбор", callback_data="style:auto"),
                InlineKeyboardButton(text="◻️ Минимализм", callback_data="style:minimal"),
            ],
            [
                InlineKeyboardButton(text="🏛 Классика", callback_data="style:classic"),
                InlineKeyboardButton(text="🎨 Акцентный", callback_data="style:accent"),
            ],
            [InlineKeyboardButton(text="✖️ Отмена", callback_data="style:cancel")],
        ]
    )


def size_keyboard() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(text="20×30", callback_data="size:20:30"),
                InlineKeyboardButton(text="30×40", callback_data="size:30:40"),
                InlineKeyboardButton(text="40×50", callback_data="size:40:50"),
            ],
            [
                InlineKeyboardButton(text="50×60", callback_data="size:50:60"),
                InlineKeyboardButton(text="50×70", callback_data="size:50:70"),
                InlineKeyboardButton(text="60×80", callback_data="size:60:80"),
            ],
            [InlineKeyboardButton(text="📐 Прочее", callback_data="size:other")],
        ]
    )


def alternatives_keyboard() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(
                    text="🔄 Показать ещё 3 варианта",
                    callback_data="alternatives:next",
                )
            ]
        ]
    )


@router.message(CommandStart())
async def start(message: Message) -> None:
    await message.answer(
        "🖼 <b>FrameMatch AI</b>\n\n"
        "Отправьте фотографию картины, укажите её размер и выберите стиль — я предложу три гармоничных "
        "варианта багета и покажу пример оформления.\n\n"
        "Цвет превью может отличаться от реального материала."
    )


@router.message(Command("help"))
async def help_command(message: Message) -> None:
    await message.answer(
        "Пришлите JPG/PNG без бликов, снятый прямо перед картиной. После загрузки выберите "
        "минимализм, классику, акцентный стиль или доверьте выбор алгоритму."
    )


@router.message(Command("cancel"))
async def cancel_command(message: Message) -> None:
    if message.from_user:
        pending_images.pop(message.from_user.id, None)
        pending_dimensions.pop(message.from_user.id, None)
        pending_custom_size.discard(message.from_user.id)
        recommendation_sessions.pop(message.from_user.id, None)
    await message.answer("Подбор отменён. Можете отправить другую картину.")


async def _download_image(message: Message, file_id: str) -> bytes | None:
    file = await message.bot.get_file(file_id)
    data = BytesIO()
    await message.bot.download_file(file.file_path, destination=data)
    raw = data.getvalue()
    try:
        image = Image.open(BytesIO(raw))
        image.verify()
    except (UnidentifiedImageError, OSError):
        await message.answer("Не удалось прочитать изображение. Отправьте JPG или PNG.")
        return None
    return raw


async def _request_size(message: Message, file_id: str) -> None:
    if not message.from_user:
        return
    raw = await _download_image(message, file_id)
    if raw is None:
        return
    pending_images[message.from_user.id] = raw
    pending_dimensions.pop(message.from_user.id, None)
    pending_custom_size.discard(message.from_user.id)
    recommendation_sessions.pop(message.from_user.id, None)
    await message.answer(
        "Выберите стандартный размер картины в сантиметрах:",
        reply_markup=size_keyboard(),
    )


@router.callback_query(F.data.startswith("size:"))
async def handle_standard_size(callback: CallbackQuery) -> None:
    if not callback.data or not callback.message:
        return
    user_id = callback.from_user.id
    if user_id not in pending_images:
        await callback.answer(
            "Изображение устарело. Отправьте его ещё раз.", show_alert=True
        )
        return
    value = callback.data.split(":")
    if value[1] == "other":
        pending_custom_size.add(user_id)
        await callback.message.edit_text(
            "Введите ширину и высоту в сантиметрах. Например: <code>35x47</code>"
        )
        await callback.answer()
        return

    width, height = float(value[1]), float(value[2])
    pending_custom_size.discard(user_id)
    pending_dimensions[user_id] = (width, height)
    await callback.message.edit_text(
        f"Размер: <b>{width:g}×{height:g} см</b>. Какой стиль вы предпочитаете?",
        reply_markup=style_keyboard(),
    )
    await callback.answer()


@router.callback_query(F.data.startswith("style:"))
async def handle_style(callback: CallbackQuery) -> None:
    if not callback.data or not callback.message:
        return
    style = callback.data.split(":", maxsplit=1)[1]
    if style == "cancel":
        pending_images.pop(callback.from_user.id, None)
        pending_dimensions.pop(callback.from_user.id, None)
        pending_custom_size.discard(callback.from_user.id)
        await callback.message.edit_text("Подбор отменён. Отправьте другую картину.")
        await callback.answer()
        return
    raw = pending_images.pop(callback.from_user.id, None)
    dimensions = pending_dimensions.pop(callback.from_user.id, None)
    if raw is None or dimensions is None:
        await callback.answer("Изображение устарело. Отправьте его ещё раз.", show_alert=True)
        return

    await callback.message.edit_text(f"{STYLE_LABELS[style]} · анализирую картину…")
    await callback.answer()
    artwork = Image.open(BytesIO(raw))
    palette = analyze_palette(artwork)
    settings = get_settings()
    insight = None
    effective_style = style
    if settings.vision_enabled and style == "auto":
        try:
            insight = await analyze_artwork(raw, settings.ollama_url, settings.vision_model)
            effective_style = insight.style
        except VisionUnavailable:
            logger.warning("Vision analysis unavailable; using palette fallback")

    matching_frames = load_catalog_for_size(*dimensions)
    if len(matching_frames) < 3:
        await callback.message.edit_text(
            f"Для размера {dimensions[0]:g}×{dimensions[1]:g} см найдено меньше трёх "
            "вариантов без стекла. Проверьте размер или отправьте картину заново."
        )
        return
    recommendations = recommend_frames(palette, matching_frames, style=effective_style)
    session = RecommendationSession(raw, dimensions, effective_style)
    session.shown_ids.update(item.frame.id for item in recommendations)
    recommendation_sessions[callback.from_user.id] = session
    if insight:
        await callback.message.answer(f"🔎 <b>AI-анализ:</b> {insight.summary}")
    await callback.message.edit_text(f"{STYLE_LABELS[style]} · найдено 3 варианта")

    for number, item in enumerate(recommendations, start=1):
        preview = render_preview(artwork, item.frame)
        formatted_price = f"{item.frame.price_rub:,}".replace(",", " ")
        caption = (
            f"<b>Вариант {number}: {item.frame.name}</b>\n"
            f"Цвет: {item.frame.color_name}\n"
            f"Материал: {item.frame.material}\n"
            f"Профиль: {item.frame.profile}, {item.frame.width_mm} мм\n\n"
            f"Размер товара: {item.frame.size}\n"
            f"Артикул: <code>{item.frame.sku}</code>\n"
            f"Цена на момент обновления: {formatted_price} ₽\n\n"
            f"{item.reason}\n\n"
            f'<a href="{item.frame.source_url}">Посмотреть пример в каталоге</a>'
        )
        product_buttons = [
            [InlineKeyboardButton(text="🛒 Карточка товара", url=item.frame.source_url)]
        ]
        if item.frame.image_url:
            product_buttons.append(
                [InlineKeyboardButton(text="🔍 Фото багета", url=item.frame.image_url)]
            )
        product_keyboard = InlineKeyboardMarkup(inline_keyboard=product_buttons)
        await callback.message.answer_photo(
            BufferedInputFile(preview, filename=f"variant-{number}.jpg"),
            caption=caption,
            reply_markup=product_keyboard,
        )
    await callback.message.answer(
        "Ничего не подошло? Покажу другие багеты без повторов.",
        reply_markup=alternatives_keyboard(),
    )


@router.callback_query(F.data == "alternatives:next")
async def handle_alternatives(callback: CallbackQuery) -> None:
    if not callback.message:
        return
    session = recommendation_sessions.get(callback.from_user.id)
    if session is None:
        await callback.answer(
            "Подбор устарел. Отправьте фотографию ещё раз.", show_alert=True
        )
        return

    remaining = [
        frame
        for frame in load_catalog_for_size(*session.dimensions)
        if frame.id not in session.shown_ids
    ]
    if len(remaining) < 3:
        await callback.message.edit_text(
            "Других подходящих вариантов для этого размера больше нет."
        )
        recommendation_sessions.pop(callback.from_user.id, None)
        await callback.answer()
        return

    await callback.message.edit_text("Подбираю ещё три варианта…")
    await callback.answer()
    artwork = Image.open(BytesIO(session.image))
    palette = analyze_palette(artwork)
    recommendations = recommend_frames(palette, remaining, style=session.style)
    session.shown_ids.update(item.frame.id for item in recommendations)

    for number, item in enumerate(recommendations, start=1):
        preview = render_preview(artwork, item.frame)
        formatted_price = f"{item.frame.price_rub:,}".replace(",", " ")
        caption = (
            f"<b>Альтернативный вариант {number}: {item.frame.name}</b>\n"
            f"Цвет: {item.frame.color_name}\n"
            f"Материал: {item.frame.material}\n"
            f"Профиль: {item.frame.profile}, {item.frame.width_mm} мм\n\n"
            f"Размер товара: {item.frame.size}\n"
            f"Артикул: <code>{item.frame.sku}</code>\n"
            f"Цена на момент обновления: {formatted_price} ₽\n\n"
            f"{item.reason}\n\n"
            f'<a href="{item.frame.source_url}">Посмотреть пример в каталоге</a>'
        )
        product_buttons = [
            [InlineKeyboardButton(text="🛒 Карточка товара", url=item.frame.source_url)]
        ]
        if item.frame.image_url:
            product_buttons.append(
                [InlineKeyboardButton(text="🔍 Фото багета", url=item.frame.image_url)]
            )
        await callback.message.answer_photo(
            BufferedInputFile(preview, filename=f"alternative-{number}.jpg"),
            caption=caption,
            reply_markup=InlineKeyboardMarkup(inline_keyboard=product_buttons),
        )
    await callback.message.answer(
        "Показать ещё варианты?",
        reply_markup=alternatives_keyboard(),
    )


@router.message(F.photo)
async def handle_photo(message: Message) -> None:
    await _request_size(message, message.photo[-1].file_id)


@router.message(F.document)
async def handle_document(message: Message) -> None:
    document = message.document
    if not document.mime_type or not document.mime_type.startswith("image/"):
        await message.answer("Пожалуйста, отправьте изображение в формате JPG или PNG.")
        return
    settings = get_settings()
    if document.file_size and document.file_size > settings.max_image_mb * 1024 * 1024:
        await message.answer(f"Изображение слишком большое. Максимум: {settings.max_image_mb} МБ.")
        return
    await _request_size(message, document.file_id)


@router.message(F.text)
async def handle_size(message: Message) -> None:
    if not message.from_user or message.from_user.id not in pending_images:
        await message.answer("Сначала отправьте фотографию картины.")
        return
    if message.from_user.id not in pending_custom_size:
        await message.answer(
            "Выберите размер кнопкой в меню или нажмите «📐 Прочее»."
        )
        return
    text = (message.text or "").lower().replace(",", ".")
    match = re.fullmatch(r"\s*(\d+(?:\.\d+)?)\s*[xх×*]\s*(\d+(?:\.\d+)?)\s*(?:см)?\s*", text)
    if not match:
        await message.answer("Не понял размер. Напишите, например: <code>40x50</code>")
        return
    width, height = (float(value) for value in match.groups())
    if not (5 <= width <= 300 and 5 <= height <= 300):
        await message.answer("Допустимый размер — от 5 до 300 см по каждой стороне.")
        return
    pending_dimensions[message.from_user.id] = (width, height)
    pending_custom_size.discard(message.from_user.id)
    await message.answer(
        f"Размер: <b>{width:g}×{height:g} см</b>. Какой характер оформления вы предпочитаете?",
        reply_markup=style_keyboard(),
    )


@router.message()
async def fallback(message: Message) -> None:
    await message.answer("Отправьте фотографию картины, и я предложу три варианта багета.")


async def main() -> None:
    logging.basicConfig(level=logging.INFO)
    settings = get_settings()
    bot = Bot(settings.bot_token, default=DefaultBotProperties(parse_mode=ParseMode.HTML))
    dispatcher = Dispatcher()
    dispatcher.include_router(router)
    await dispatcher.start_polling(bot)


if __name__ == "__main__":
    asyncio.run(main())
