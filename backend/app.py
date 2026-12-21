from pathlib import Path
from typing import Dict, Any, Optional, List
from fastapi import FastAPI, HTTPException, Query, Request
from fastapi.staticfiles import StaticFiles
from fastapi.responses import FileResponse, Response
from pydantic import BaseModel

from backend.database import (
    init_db,
    get_all_cards,
    get_cards_metadata,
    get_known_vocabulary,
    sample_vocab_for_prompt,
    get_dictionary_words,
    get_word_by_id,
    get_all_vocab_lemma_tokens,
    update_word_record,
    sync_master_vocabulary,
    add_live_phrase,
    record_exercise_attempt,
    get_mistake_radar,
    import_pack_data,
    update_card_status,
)
from backend.tts_service import (
    AUDIO_DIR,
    synthesize_text,
    generate_missing_audio_all,
    VOICE_DE_MALE,
    VOICE_UK,
)
from backend.pack import parse_pack
from backend.review import Rating, get_review_queue, record_review
from backend.exercise_engine import (
    build_context_exercises,
    get_grammar_labs_overview,
    get_grammar_lab_detail,
)
from backend.mp3_exporter import build_mp3_lesson
from backend.tatoeba_service import get_tatoeba_status, search_tatoeba

BASE_DIR = Path(__file__).resolve().parent.parent
FRONTEND_DIR = BASE_DIR / "frontend"
STARTER_PACK_PATH = BASE_DIR / "data" / "packs" / "starter_pack.json"

app = FastAPI(title="Deutsch im Kontext — Навчальний комбайн")


@app.middleware("http")
async def disable_static_cache(request: Request, call_next):
    response = await call_next(request)
    if request.url.path == "/" or request.url.path.startswith("/static/"):
        response.headers["Cache-Control"] = "no-store, no-cache, must-revalidate, max-age=0"
        response.headers["Pragma"] = "no-cache"
        response.headers["Expires"] = "0"
    return response


class CardStatusUpdate(BaseModel):
    mastery_level: Optional[int] = None
    is_favorite: Optional[int] = None


class WordStatusUpdate(BaseModel):
    status: Optional[str] = None
    is_favorite: Optional[int] = None


class LivePhraseRequest(BaseModel):
    de: str
    uk: str
    focus_word: str = ""
    note: str = ""
    generate_tts: bool = True


class ExerciseAttemptRequest(BaseModel):
    exercise_type: str
    is_correct: bool
    module_slug: str = ""
    word_lemma: str = ""
    grammar_tag: str = ""


class PromptBuildRequest(BaseModel):
    mode: str = "word_list"
    category_name: str = "Нова підбірка"
    user_input: str
    include_known_vocab: bool = True


class PackImportRequest(BaseModel):
    json_text: str
    generate_tts: bool = True
    preview: bool = False


class OnDemandTTSRequest(BaseModel):
    text: str
    lang: str = "de"
    slow: bool = False
    clean_lemma: bool = False


class ReviewRequest(BaseModel):
    rating: Rating


@app.on_event("startup")
async def startup_event():
    init_db()
    AUDIO_DIR.mkdir(parents=True, exist_ok=True)
    meta = get_cards_metadata()
    if meta["total_cards"] == 0 and STARTER_PACK_PATH.exists():
        try:
            pack_data = parse_pack(STARTER_PACK_PATH.read_text(encoding="utf-8"))
            import_pack_data(pack_data)
            print("[Startup] Imported starter_pack.json into SQLite database.")
        except Exception as e:
            print(f"[Startup Warning] Could not import starter pack: {e}")
    sync_master_vocabulary()


@app.get("/api/cards")
def api_get_cards(
    pack_type: Optional[str] = Query(None),
    category: Optional[str] = Query(None),
    search: Optional[str] = Query(None),
):
    cards = get_all_cards(pack_type=pack_type, category=category, search=search)
    meta = get_cards_metadata()
    return {
        "cards": cards,
        "categories": meta["categories"],
        "total_cards": meta["total_cards"],
        "total_sentences": meta["total_sentences"],
    }


@app.get("/api/vocab")
def api_get_vocab():
    vocab = get_known_vocabulary()
    return {"vocab": vocab, "count": len(vocab)}


@app.get("/api/words")
def api_get_words(
    pos: Optional[str] = Query(None),
    status: Optional[str] = Query(None),
    module_slug: Optional[str] = Query(None),
    source_list: Optional[str] = Query(None),
    search: Optional[str] = Query(None),
):
    return get_dictionary_words(
        pos=pos,
        status=status,
        module_slug=module_slug,
        source_list=source_list,
        search=search,
    )


@app.post("/api/words/sync")
def api_sync_words():
    return {"ok": True, "sync": sync_master_vocabulary()}


@app.patch("/api/words/{word_id}")
def api_update_word(word_id: int, payload: WordStatusUpdate):
    update_word_record(word_id, status=payload.status, is_favorite=payload.is_favorite)
    return {"ok": True}


@app.get("/api/tatoeba/status")
def api_tatoeba_status():
    return get_tatoeba_status()


@app.get("/api/tatoeba/search")
def api_tatoeba_search(
    q: str = Query(""),
    word_id: Optional[int] = Query(None),
    max_level: str = Query("B1"),
    limit: int = Query(12, ge=1, le=50),
    uk_only: bool = Query(False),
):
    extra_forms: List[str] = []
    preposition: Optional[str] = None
    display_label = q.strip()

    if word_id is not None:
        w = get_word_by_id(word_id)
        if not w:
            raise HTTPException(status_code=404, detail="Слово не знайдено.")
        q = w["spoken_lemma"] or w["lemma"]
        display_label = w["display_headword"]
        morph = w.get("morphology") or {}
        for key in ("praesens_er", "praeteritum", "perfekt", "plural"):
            if morph.get(key):
                extra_forms.append(str(morph[key]))
        if w.get("plural") and len(w["plural"]) >= 3 and not w["plural"].startswith("-"):
            extra_forms.append(w["plural"])
        if morph.get("preposition"):
            preposition = str(morph["preposition"])

    if not q.strip():
        return {"ready": get_tatoeba_status()["ready"], "query": "", "results": [], "total_candidates": 0}

    vocab_tokens = get_all_vocab_lemma_tokens()
    res = search_tatoeba(
        q,
        max_level=max_level,
        limit=limit,
        uk_only=uk_only,
        extra_forms=extra_forms,
        preposition=preposition,
        user_vocab_lemmas=vocab_tokens,
    )
    res["display_label"] = display_label or q
    return res


@app.post("/api/live-phrase")
async def api_add_live_phrase(req: LivePhraseRequest):
    if not req.de.strip() or not req.uk.strip():
        raise HTTPException(status_code=400, detail="Введіть німецьке речення та переклад.")
    res = add_live_phrase(req.de, req.uk, focus_word=req.focus_word, note=req.note)
    tts_stats = {"generated": 0, "failed": 0}
    if req.generate_tts:
        tts_stats = await generate_missing_audio_all(sentence_ids=[res["sentence_id"]])
    return {"ok": True, "result": res, "tts": tts_stats}


@app.get("/api/exercises/context")
def api_context_exercises(
    category: Optional[str] = Query(None),
    ladder: bool = Query(False),
):
    return build_context_exercises(category=category, ladder=ladder)


@app.get("/api/grammar/modules")
def api_grammar_modules():
    return {"modules": get_grammar_labs_overview()}


@app.get("/api/grammar/modules/{slug}")
def api_grammar_module_detail(slug: str):
    detail = get_grammar_lab_detail(slug)
    if not detail:
        raise HTTPException(status_code=404, detail="Граматичний розділ не знайдено.")
    return detail


@app.post("/api/exercises/attempt")
def api_record_attempt(req: ExerciseAttemptRequest):
    record_exercise_attempt(
        exercise_type=req.exercise_type,
        is_correct=req.is_correct,
        module_slug=req.module_slug,
        word_lemma=req.word_lemma,
        grammar_tag=req.grammar_tag,
    )
    return {"ok": True}


@app.get("/api/radar")
def api_get_radar():
    return get_mistake_radar()


@app.get("/api/export-mp3")
def api_export_mp3(
    pattern: str = Query("random_word_3"),
    category: Optional[str] = Query(None),
    pause: float = Query(1.8),
):
    mp3_bytes = build_mp3_lesson(pattern=pattern, category=category, pause_sec=pause)
    if not mp3_bytes:
        raise HTTPException(
            status_code=400,
            detail="Немає закешованих MP3-файлів для обраного фільтра. Спочатку згенеруйте озвучку.",
        )
    filename = f"deutsch_lesson_{pattern}.mp3"
    return Response(
        content=mp3_bytes,
        media_type="audio/mpeg",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


@app.get("/api/review/queue")
def api_review_queue():
    return {"queue": get_review_queue()}


@app.post("/api/review/{card_id}")
def api_record_review(card_id: int, req: ReviewRequest):
    try:
        return record_review(card_id, req.rating)
    except LookupError as error:
        raise HTTPException(status_code=404, detail=str(error)) from error
    except ValueError as error:
        raise HTTPException(status_code=409, detail=str(error)) from error


@app.patch("/api/cards/{card_id}")
def api_update_card(card_id: int, payload: CardStatusUpdate):
    update_card_status(
        card_id=card_id,
        mastery_level=payload.mastery_level,
        is_favorite=payload.is_favorite,
    )
    return {"ok": True}


@app.post("/api/build-prompt")
def api_build_prompt(req: PromptBuildRequest):
    vocab = get_known_vocabulary(reviewed_only=True) if req.include_known_vocab else []
    known_words_str = (
        ", ".join(f"{v['headword']} ({v['translation']})" for v in vocab)
        if vocab
        else "Базова лексика A1–A2"
    )
    sampled = sample_vocab_for_prompt(limit=24) if req.include_known_vocab else []
    sampled_str = (
        ", ".join(f"{w['lemma']} ({w['translation']})" for w in sampled)
        if sampled
        else ""
    )
    cross_block = (
        f"\nПРІОРИТЕТНІ СЛОВА ЗІ СЛОВНИКА КОРИСТУВАЧА ДЛЯ ПЕРЕХРЕСНИХ РЕЧЕНЬ (Smart i+1 Pool — бажано вплітати 2–3 з них у речення):\n{sampled_str}\n"
        if sampled_str
        else ""
    )

    tatoeba_block = ""
    if req.mode == "word_list" and get_tatoeba_status().get("ready"):
        target_lines = [ln.strip() for ln in req.user_input.splitlines() if ln.strip()][:6]
        tatoeba_hints: List[str] = []
        vocab_tokens = get_all_vocab_lemma_tokens()
        for ln in target_lines:
            term = ln.split("\t")[0].split("—")[0].split(" - ")[0].strip()
            if not term:
                continue
            found = search_tatoeba(term, max_level="B1", limit=2, user_vocab_lemmas=vocab_tokens)
            for hit in found.get("results", [])[:2]:
                tr = hit["uk"] or hit["en"]
                tr_part = f" ({tr})" if tr else ""
                tatoeba_hints.append(f"- [{term} · {hit['level']}] {hit['de']}{tr_part}")
        if tatoeba_hints:
            tatoeba_block = (
                "\nОПОРНІ СТАНДАРТНІ ФРАЗИ З TATOEBA (≤ B1, реальне вживання — бери за орієнтир природності, не перевищуй рівень B1):\n"
                + "\n".join(tatoeba_hints)
                + "\n"
            )

    mode_label = (
        "Список слів для вивчення у різних формах"
        if req.mode == "word_list"
        else "Граматична підтема (спецтема)"
    )

    prompt = f"""Ти — експертний викладач німецької мови та лінгвіст. Створи навчальний JSON-пакет для додатку вивчення німецької мови в контексті речень.

РЕЖИМ: {mode_label}
КАТЕГОРІЯ / ПІДТЕМА: {req.category_name}
ЗАВДАННЯ ВІД КОРИСТУВАЧА:
{req.user_input.strip()}

АКТИВНИЙ СЛОВНИК КОРИСТУВАЧА (Метод i+1 — обов'язково вплітай ці вже знайомі слова в речення разом із новими словами!):
{known_words_str}
{cross_block}{tatoeba_block}
ПОКРОКОВИЙ ПЛАН ТА ВИМОГИ ДО ГЕНЕРАЦІЇ:
1. Для кожного цільового слова створи окрему картку (`cards`) з 3 реченнями прогресивної складності:
   - `"просте"` (A1–A2): 4–7 слів, прямий або питальний порядок слів, базова форма (Nominativ або базовий Präsens).
   - `"середнє"` (A2–B1): зміна форми слова (Akkusativ / Dativ / множина) та обов'язкова рамкова конструкція речення (Satzklammer: Perfekt `haben/sein ... Partizip II`, Präteritum або модальне дієслово).
   - `"складніше"` (B1–B2): складнопідрядне речення зі сполучником (`damit`, `weil`, `obwohl`, `wenn`, `dass`) або інфінітивним зворотом (`um ... zu`), де дієслово стоїть у кінці, або подвійне керування (`Dativ + Akkusativ`).
2. ЗОЛОТЕ ПРАВИЛО ПЕРЕХРЕСНИХ РЕЧЕНЬ (Cross-Pollination): обов'язково роби перехресні речення зі слів із словника користувача! Кожне згенероване речення для цільового слова має одночасно включати ще 2–4 слова з поточного списку або з активного словника користувача.
3. У полі `complexity_notes` напиши 2–3 конкретні пункти розбору (Satzklammer, відмінок, керування).
4. У полі `tokens` розбери важливі слова в реченні:
   - `word`: точне слово в реченні; `lemma` (опціонально): словникова форма (якщо слово вже є в базі, `popup` можна не дублювати — база підтягне його автоматично!); `occurrence` (опціонально: 1, 2 — якщо слово повторюється двічі); `frame_id` / `phrase_id` для рамок і сталих виразів.
   - `pos`: `"noun_m"`, `"noun_f"`, `"noun_n"`, `"noun_pl"`, `"verb"`, `"conj"`.
   - `popup` (для нових слів): для іменника `"type": "noun"`, `singular_nom`, `plural_nom`, `context_case`; для дієслова `"type": "verb"`, `infinitive`, `praesens` (із `[...]` навколо зміненої голосної, напр. `"du g[i]bst"`), `praeteritum`, `perfekt`, `note`, `constructions`.

Поверни ВИКЛЮЧНО валідний JSON за структурою додатку (`pack_title`, `category`, `pack_type`, `description`, `cards`)."""
    return {"prompt": prompt, "known_words_count": len(vocab), "sampled_pool_count": len(sampled)}


@app.post("/api/import-pack")
async def api_import_pack(req: PackImportRequest):
    try:
        pack = parse_pack(req.json_text)
    except ValueError as error:
        raise HTTPException(status_code=400, detail=str(error)) from error

    result = import_pack_data(pack, preview=req.preview)
    tts_stats = {"generated": 0, "failed": 0, "failed_sentence_ids": []}
    if req.generate_tts and not req.preview:
        tts_stats = await generate_missing_audio_all(sentence_ids=result["audio_sentence_ids"])

    return {"ok": True, "import": result, "tts": tts_stats}


@app.post("/api/generate-audio")
async def api_generate_audio(force: bool = False):
    stats = await generate_missing_audio_all(force=force)
    return {"ok": True, "stats": stats}


@app.post("/api/tts")
async def api_tts_single(req: OnDemandTTSRequest):
    voice = VOICE_DE_MALE if req.lang == "de" else VOICE_UK
    rate = "-22%" if req.slow else "+0%"
    try:
        url = await synthesize_text(req.text, voice=voice, rate=rate, clean_lemma=req.clean_lemma)
        return {"ok": True, "url": url}
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


app.mount("/audio", StaticFiles(directory=str(AUDIO_DIR), check_dir=False), name="audio")
app.mount("/static", StaticFiles(directory=str(FRONTEND_DIR)), name="static")


@app.get("/")
def serve_index():
    return FileResponse(str(FRONTEND_DIR / "index.html"))
