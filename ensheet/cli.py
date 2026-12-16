import argparse
from pathlib import Path

from ensheet.pipeline import run
from ensheet.separate import SEPARATION_MODELS


def main() -> None:
    parser = argparse.ArgumentParser(prog="ensheet", description="Audio file -> piano MIDI, MusicXML and PDF.")
    parser.add_argument("audio", type=Path)
    parser.add_argument("-o", "--out", type=Path, default=Path("out"))
    parser.add_argument("--grid", type=int, default=16, choices=[4, 8, 16, 32],
                        help="finest plain note value (16 = sixteenths); triplets etc. are picked per beat")
    parser.add_argument("--no-tuplets", action="store_true", help="only plain divisions: no triplets, quintuplets...")
    parser.add_argument("--separate", choices=SEPARATION_MODELS,
                        help="split instruments with this separation model and transcribe each on its own (drums skipped)")
    parser.add_argument("--arrange", action="store_true",
                        help="melody in the right hand, bass and chords in the left, instead of every note heard")
    args = parser.parse_args()
    if not args.audio.is_file():
        parser.error(f"no such file: {args.audio}")
    for output_path in run(args.audio, args.out, args.grid, not args.no_tuplets, separation=args.separate, arrange=args.arrange):
        print(output_path)


if __name__ == "__main__":
    main()
