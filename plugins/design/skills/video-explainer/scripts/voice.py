"""Speak a narration text file into one WAV with a locally installed Kokoro. Never downloads.

usage: voice.py NARRATION OUT.wav [--voice af_heart]
Lines that start with '#' are scene labels and are not spoken. Exit 2: nothing was written.
"""
import argparse
import importlib.util
import io
import os
import sys

NEEDED = ("kokoro", "soundfile", "en_core_web_sm")
RATE = 24000  # Kokoro's output sample rate


def main(argv=None):
    parser = argparse.ArgumentParser(description="Narration text to one WAV, local Kokoro only.")
    parser.add_argument("narration")
    parser.add_argument("out")
    parser.add_argument("--voice", default="af_heart", help="English voice: af_, am_, bf_ or bm_")
    args = parser.parse_args(argv)

    def refuse(why):
        print("voice: " + why, file=sys.stderr)
        return 2

    if not args.voice.startswith(("af_", "am_", "bf_", "bm_")):
        return refuse("only English voices (af_, am_, bf_, bm_) are supported")
    if os.path.lexists(args.out):
        return refuse("%s exists; choose another name" % args.out)
    try:
        with open(args.narration, encoding="utf-8") as fh:
            lines = [line.strip() for line in fh]
    except (OSError, UnicodeError) as exc:
        return refuse(str(exc))
    text = "\n".join(line for line in lines if line and not line.startswith("#"))
    if not text:
        return refuse("no narration to speak in %s" % args.narration)
    # en_core_web_sm is checked here because Kokoro's English front end would fetch it by itself
    missing = [name for name in NEEDED if importlib.util.find_spec(name) is None]
    if missing:
        return refuse("not installed: %s" % ", ".join(missing))

    # set before the import below: no model download, no usage report
    for key in ("HF_HUB_OFFLINE", "HF_HUB_DISABLE_TELEMETRY", "DO_NOT_TRACK"):
        os.environ[key] = "1"
    try:
        import numpy
        import soundfile
        from kokoro import KPipeline

        pipeline = KPipeline(lang_code=args.voice[0])
        parts = [audio for _, _, audio in pipeline(text, voice=args.voice)]
        wav = io.BytesIO()
        soundfile.write(wav, numpy.concatenate(parts), RATE, format="WAV")
    except Exception as exc:  # a model or voice that is not cached surfaces here
        return refuse("%s: %s" % (type(exc).__name__, exc))
    try:
        # "x" refuses a file or link that appeared while Kokoro was speaking
        fh = open(args.out, "xb")
        try:
            with fh:
                fh.write(wav.getvalue())
        except OSError:
            os.remove(args.out)  # the partial file this run created
            raise
    except OSError as exc:
        return refuse(str(exc))
    print("wrote " + args.out)
    return 0


if __name__ == "__main__":
    sys.exit(main())
