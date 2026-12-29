from pathlib import Path
from typing import Dict, Any, Optional, List, Literal
from fastapi import BackgroundTasks, Body, FastAPI, HTTPException, Query, Request
from fastapi.staticfiles import StaticFiles
from fastapi.responses import FileResponse, Response
from pydantic import BaseModel, Field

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
    get_exercise_ratings,
    set_exercise_rating,
    export_progress_payload,
    import_progress_payload,
    import_pack_data,
    update_card_status,
)
from backend.tts_service import (
    AUDIO_DIR,
    build_spaced_audio,
    cleanup_orphan_audio_files,
    resolve_voice_for_audio_url,
    synthesize_articulated,
    synthesize_text,
    generate_missing_audio_all,
    VOICE_DE_MALE,
    VOICE_UK,
)
from backend.pack import parse_pack
from backend.review import Rating, get_review_queue, record_review
from backend.today import get_today_count_payload, get_today_session
from backend.exercise_engine import (
    WORD_MASTERY_EXERCISES,
    build_context_exercises,
    compute_word_mastery_map,
    find_grammar_target_by_tag,
    format_exercise_label,
    get_grammar_labs_overview,
    get_grammar_lab_detail,
    get_progress_dashboard,
    migrate_legacy_grammar_keys,
)
from backend.mp3_exporter import build_mp3_lesson
from backend.tatoeba_service import get_tatoeba_status, search_tatoeba
from backend.word_activation import (
    ActivationNeedsDraft,
    activate_batch,
    activate_word,
    get_word_activate_draft,
)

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
    mastery_level: Optional[int] = Field(None, ge=0, le=5)
    is_favorite: Optional[int] = Field(None, ge=0, le=1)


class WordStatusUpdate(BaseModel):
    status: Optional[Literal["backlog", "learning", "mastered", "auto"]] = None
    is_favorite: Optional[int] = Field(None, ge=0, le=1)


class LivePhraseRequest(BaseModel):
    de: str = Field(..., min_length=1, max_length=500)
    uk: str = Field(..., min_length=1, max_length=500)
    focus_word: str = Field("", max_length=120)
    note: str = Field("", max_length=500)
    generate_tts: bool = True


class ExerciseAttemptRequest(BaseModel):
    exercise_type: str
    is_correct: bool
    module_slug: str = ""
    word_lemma: str = ""
    grammar_tag: str = ""
    item_key: str = ""
    revealed: bool = False
    log_error: bool = True
    same_screen_retry: bool = False
    used_hint: bool = False


class ExerciseRatingRequest(BaseModel):
    exercise_key: str = Field(..., min_length=1, max_length=80)
    rating: Optional[Literal["like", "meh", "drop"]] = None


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
    text: str = Field(..., min_length=1, max_length=1000)
    lang: Literal["de", "uk"] = "de"
    slow: bool = False
    clean_lemma: bool = False


class ReviewRequest(BaseModel):
    rating: Rating
    direction: Optional[Literal["de_to_uk", "uk_to_de"]] = None
    allow_early: bool = False


class DraftSentenceInput(BaseModel):
    de: str = ""
    uk: str = ""
    level: str = "A2"


class ActivateWordRequest(BaseModel):
    sentences: Optional[List[DraftSentenceInput]] = None
    generate_tts: bool = True


class ActivateBatchRequest(BaseModel):
    limit: int = Field(5, ge=1, le=10)
    generate_tts: bool = True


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
    migrate_legacy_grammar_keys()
    compute_word_mastery_map(sync_db_status=True)


@app.get("/api/health")
def api_health():
    return {"ok": True}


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
    data = get_dictionary_words(
        pos=pos,
        status=status,
        module_slug=module_slug,
        source_list=source_list,
        search=search,
    )
    mastery_map = compute_word_mastery_map(sync_db_status=False)
    for w in data["words"]:
        m = mastery_map.get(w["lemma"])
        if m and m["total_items"] > 0:
            w["exercise_mastery"] = {
                "passed_items": m["passed_items"],
                "total_items": m["total_items"],
                "failed_items": m["failed_items"],
                "stage": m["stage"],
                "mastery_stage": m.get("mastery_stage", 0),
                "needs_refresh": bool(m.get("needs_refresh")),
                "due_at": m.get("due_at", ""),
                "first_fail": m["first_fail"],
            }
    return data


@app.post("/api/words/sync")
def api_sync_words():
    sync_res = sync_master_vocabulary()
    migrate_legacy_grammar_keys()
    compute_word_mastery_map(sync_db_status=True)
    return {"ok": True, "sync": sync_res}


@app.get("/api/words/{word_id}/draft-card")
def api_word_draft_card(word_id: int):
    draft = get_word_activate_draft(word_id)
    if not draft:
        raise HTTPException(status_code=404, detail="Слово не знайдено.")
    return draft


@app.post("/api/words/activate-batch")
def api_activate_word_batch(
    background_tasks: BackgroundTasks,
    req: Optional[ActivateBatchRequest] = None,
):
    payload = req or ActivateBatchRequest()
    res = activate_batch(limit=payload.limit, generate_tts=payload.generate_tts)
    all_sentence_ids: List[int] = []
    for item in res.get("activated", []):
        all_sentence_ids.extend(item.get("sentence_ids") or [])
    if payload.generate_tts and all_sentence_ids:
        background_tasks.add_task(generate_missing_audio_all, False, sentence_ids=all_sentence_ids)
        res["tts_pending"] = True
    return res


@app.post("/api/words/{word_id}/activate")
def api_activate_word(
    word_id: int,
    background_tasks: BackgroundTasks,
    req: Optional[ActivateWordRequest] = None,
):
    payload = req or ActivateWordRequest()
    sentence_inputs = (
        [s.model_dump() for s in payload.sentences] if payload.sentences else None
    )
    try:
        res = activate_word(
            word_id,
            sentences=sentence_inputs,
            generate_tts=payload.generate_tts,
        )
    except LookupError as error:
        raise HTTPException(status_code=404, detail=str(error)) from error
    except (ActivationNeedsDraft, ValueError) as error:
        raise HTTPException(status_code=400, detail=str(error)) from error
    if res.get("tts_pending") and res.get("sentence_ids"):
        background_tasks.add_task(
            generate_missing_audio_all, False, sentence_ids=res["sentence_ids"]
        )
    return res


@app.patch("/api/words/{word_id}")
def api_update_word(word_id: int, payload: WordStatusUpdate):
    updated = update_word_record(word_id, status=payload.status, is_favorite=payload.is_favorite)
    if not updated:
        raise HTTPException(status_code=404, detail="Слово не знайдено.")
    if payload.status == "auto":
        compute_word_mastery_map(sync_db_status=True)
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
    if req.generate_tts and not res.get("duplicate"):
        tts_stats = await generate_missing_audio_all(sentence_ids=[res["sentence_id"]])
    return {"ok": True, "result": res, "tts": tts_stats}


@app.get("/api/exercises/context")
def api_context_exercises(
    category: Optional[str] = Query(None),
    ladder: bool = Query(False),
    smart: bool = Query(True),
):
    return build_context_exercises(category=category, ladder=ladder, smart_sort=smart)


@app.get("/api/grammar/modules")
def api_grammar_modules():
    return {"modules": get_grammar_labs_overview()}


@app.get("/api/grammar/modules/{slug}")
def api_grammar_module_detail(slug: str, smart: bool = Query(True)):
    detail = get_grammar_lab_detail(slug, smart_sort=smart)
    if not detail:
        raise HTTPException(status_code=404, detail="Граматичний розділ не знайдено.")
    return detail


@app.post("/api/exercises/attempt")
def api_record_attempt(req: ExerciseAttemptRequest):
    item_state = record_exercise_attempt(
        exercise_type=req.exercise_type,
        is_correct=req.is_correct,
        module_slug=req.module_slug,
        word_lemma=req.word_lemma,
        grammar_tag=req.grammar_tag,
        item_key=req.item_key,
        revealed=req.revealed,
        log_error=req.log_error,
        same_screen_retry=req.same_screen_retry,
        used_hint=req.used_hint,
    )
    if req.exercise_type in WORD_MASTERY_EXERCISES and req.word_lemma:
        compute_word_mastery_map(sync_db_status=True)
    return {"ok": True, "item_state": item_state}


@app.get("/api/progress/dashboard")
def api_progress_dashboard():
    return get_progress_dashboard()


@app.get("/api/radar")
def api_get_radar():
    data = get_mistake_radar()
    for row in data.get("by_exercise", []):
        row["label"] = format_exercise_label(row.get("exercise_type", ""))
    for row in data.get("weak_tags", []):
        target = find_grammar_target_by_tag(row.get("grammar_tag", ""))
        if target:
            row["target"] = target
    return data


@app.get("/api/exercise-ratings")
def api_get_exercise_ratings():
    return {"ratings": get_exercise_ratings()}


@app.post("/api/exercise-ratings")
def api_set_exercise_rating(req: ExerciseRatingRequest):
    try:
        ratings = set_exercise_rating(req.exercise_key, req.rating)
    except ValueError as error:
        raise HTTPException(status_code=400, detail=str(error)) from error
    return {"ok": True, "ratings": ratings}


@app.get("/api/progress/export")
def api_export_progress():
    return export_progress_payload()


@app.post("/api/progress/import")
def api_import_progress(payload: Dict[str, Any] = Body(...)):
    try:
        stats = import_progress_payload(payload)
    except ValueError as error:
        raise HTTPException(status_code=400, detail=str(error)) from error
    return {"ok": True, "import": stats}


@app.get("/api/export-csv")
def api_export_csv():
    import csv
    import io

    cards = get_all_cards()
    out = io.StringIO()
    out.write("\ufeff")
    writer = csv.writer(out)
    writer.writerow(["headword", "translation", "level", "de", "uk", "audio_de_normal"])
    for card in cards:
        for sent in card.get("sentences") or []:
            writer.writerow(
                [
                    card.get("headword", ""),
                    card.get("translation", ""),
                    sent.get("level", ""),
                    sent.get("de", ""),
                    sent.get("uk", ""),
                    sent.get("audio_de_normal", ""),
                ]
            )
    return Response(
        content=out.getvalue().encode("utf-8"),
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": 'attachment; filename="deutsch_karten.csv"'},
    )


@app.get("/api/export-mp3")
def api_export_mp3(
    pattern: Literal["random_word_3", "recall", "immersion", "de_only", "de_fast"] = Query("random_word_3"),
    category: Optional[str] = Query(None),
    pause: float = Query(1.8, ge=0.5, le=10.0),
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
def api_review_queue(direction: Optional[Literal["de_to_uk", "uk_to_de"]] = Query(None)):
    return {"queue": get_review_queue(direction=direction)}


@app.get("/api/today/session")
def api_today_session(limit: int = Query(12, ge=1, le=30)):
    return get_today_session(limit=limit)


@app.get("/api/today/counts")
def api_today_counts():
    return get_today_count_payload()


@app.post("/api/review/{card_id}")
def api_record_review(card_id: int, req: ReviewRequest):
    try:
        return record_review(card_id, req.rating, direction=req.direction, allow_early=req.allow_early)
    except LookupError as error:
        raise HTTPException(status_code=404, detail=str(error)) from error
    except ValueError as error:
        raise HTTPException(status_code=409, detail=str(error)) from error


@app.patch("/api/cards/{card_id}")
def api_update_card(card_id: int, payload: CardStatusUpdate):
    updated = update_card_status(
        card_id=card_id,
        mastery_level=payload.mastery_level,
        is_favorite=payload.is_favorite,
    )
    if not updated:
        raise HTTPException(status_code=404, detail="Картку не знайдено.")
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
   - `"складніше"` (B1, стеля — НЕ вище B1): природне щоденне складнопідрядне речення зі сполучником (`damit`, `weil`, `obwohl`, `wenn`, `dass`) або інфінітивним зворотом (`um ... zu`), де дієслово стоїть у кінці, або подвійне керування (`Dativ + Akkusativ`). Без канцеляризмів і літературного B2/C1!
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


@app.post("/api/audio/cleanup")
def api_cleanup_audio():
    return {"ok": True, **cleanup_orphan_audio_files()}


@app.post("/api/tts")
async def api_tts_single(req: OnDemandTTSRequest):
    clean_text = req.text.strip()
    if not clean_text:
        raise HTTPException(status_code=400, detail="Порожній текст для озвучки.")
    voice = VOICE_DE_MALE if req.lang == "de" else VOICE_UK
    rate = "-22%" if req.slow else "+0%"
    try:
        url = await synthesize_text(clean_text, voice=voice, rate=rate, clean_lemma=req.clean_lemma)
        return {"ok": True, "url": url}
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


@app.get("/api/audio-spaced")
async def api_audio_spaced(
    text: str = Query(..., min_length=1, max_length=600),
    gap_ms: int = Query(250, ge=0, le=2000),
    slow: bool = Query(False),
    url: Optional[str] = Query(None),
):
    clean_text = text.strip()
    if not clean_text:
        raise HTTPException(status_code=400, detail="Порожній текст для озвучки.")
    voice = resolve_voice_for_audio_url(url)
    rate = "-22%" if slow else "+0%"
    try:
        if gap_ms <= 0 or len(clean_text.split()) < 2:
            normal_url = await synthesize_text(clean_text, voice=voice, rate=rate)
            filepath = AUDIO_DIR / normal_url.rsplit("/", 1)[-1]
            return Response(
                content=filepath.read_bytes(),
                media_type="audio/mpeg",
                headers={"Cache-Control": "public, max-age=3600"},
            )
        mp3_path, boundaries = await synthesize_articulated(clean_text, voice=voice, rate=rate)
        audio_bytes, media_type = build_spaced_audio(mp3_path, boundaries, gap_ms)
        return Response(
            content=audio_bytes,
            media_type=media_type,
            headers={"Cache-Control": "public, max-age=3600"},
        )
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


app.mount("/audio", StaticFiles(directory=str(AUDIO_DIR), check_dir=False), name="audio")
app.mount("/static", StaticFiles(directory=str(FRONTEND_DIR)), name="static")


@app.get("/")
def serve_index():
    return FileResponse(str(FRONTEND_DIR / "index.html"))
