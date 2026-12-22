import argparse
import asyncio
import sys
from pathlib import Path

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8")
if hasattr(sys.stderr, "reconfigure"):
    sys.stderr.reconfigure(encoding="utf-8")

from backend.database import init_db, import_pack_data, get_known_vocabulary
from backend.pack import parse_pack
from backend.tts_service import cleanup_orphan_audio_files, generate_missing_audio_all


def cmd_import(file_path: str, run_tts: bool, preview: bool) -> None:
    path = Path(file_path)
    if not path.exists():
        print(f"[Error] File not found: {path}")
        sys.exit(1)

    try:
        pack_data = parse_pack(path.read_text(encoding="utf-8-sig"))
    except (ValueError, OSError) as error:
        sys.exit(f"[Error] {error}")
    res = import_pack_data(pack_data, preview=preview)
    counts = res["counts"]
    print(f"Нових: {counts['new']}; змінених: {counts['changed']}; незмінних: {counts['unchanged']}.")
    if preview or not res["imported_cards"]:
        return
    print(
        f"[OK] Imported pack #{res['pack_id']}: "
        f"{res['imported_cards']} cards, {res['imported_sentences']} sentences."
    )
    if run_tts:
        print("[TTS] Generating MP3 audio files via Edge-TTS...")
        stats = asyncio.run(generate_missing_audio_all(sentence_ids=res["audio_sentence_ids"]))
        print(
            f"[TTS OK] Generated: {stats['generated']}, Failed: {stats['failed']} "
            f"(Total checked: {stats['total_checked']})"
        )
        if stats["failed"]:
            print(f"ID речень для повторної озвучки: {stats['failed_sentence_ids']}")


def cmd_export_vocab(include_all: bool) -> None:
    init_db()
    vocab = get_known_vocabulary(reviewed_only=not include_all)
    if not vocab:
        print("База слів порожня." if include_all else "Базова лексика A1–A2")
        return
    print(f"{'Усі картки' if include_all else 'Активний словник користувача'} ({len(vocab)} слів):")
    for item in vocab:
        print(
            f"- {item['headword']} — {item['translation']} "
            f"[{item['category']}]"
        )


def cmd_tts(force: bool) -> None:
    init_db()
    print("[TTS] Generating audio for sentences...")
    stats = asyncio.run(generate_missing_audio_all(force=force))
    print(f"[TTS OK] {stats}")


def main() -> None:
    parser = argparse.ArgumentParser(
        description="CLI для управління навчальними пакетами та озвучкою"
    )
    sub = parser.add_subparsers(dest="command")

    p_import = sub.add_parser("import", help="Імпортувати JSON-пакет у базу даних")
    p_import.add_argument("file", help="Шлях до JSON-файлу пакету")
    p_import.add_argument(
        "--tts", action="store_true", help="Одразу згенерувати MP3 озвучку"
    )
    p_import.add_argument("--preview", action="store_true", help="Перевірити пакет без імпорту")

    p_vocab = sub.add_parser(
        "export-vocab", help="Вивести слова, які користувач згадав двічі поспіль (i+1)"
    )
    p_vocab.add_argument("--all", action="store_true", help="Вивести всі картки")

    p_tts = sub.add_parser("tts", help="Згенерувати відсутні MP3-файли озвучки")
    p_tts.add_argument(
        "--force", action="store_true", help="Перегенерувати всі аудіофайли"
    )
    sub.add_parser("cleanup-audio", help="Видалити осиротілі MP3-файли озвучки")

    args = parser.parse_args()
    if args.command == "import":
        cmd_import(args.file, args.tts, args.preview)
    elif args.command == "export-vocab":
        cmd_export_vocab(args.all)
    elif args.command == "tts":
        cmd_tts(args.force)
    elif args.command == "cleanup-audio":
        res = cleanup_orphan_audio_files()
        print(f"Видалено осиротілих файлів: {res['removed_files']} ({res['freed_kb']} КБ).")
    else:
        parser.print_help()


if __name__ == "__main__":
    main()
