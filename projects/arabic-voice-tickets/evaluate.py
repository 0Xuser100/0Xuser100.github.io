"""Evaluate the live localhost API on three FLEURS clips and the held-out text intents."""
import csv
import io
import json
import os
import subprocess
import tarfile
import tempfile
import time
from pathlib import Path
from urllib.error import HTTPError
from urllib.request import Request, urlopen

from routing import Router, normalize

REVISION = "4683b04af03d2d9549064c7d72060a9a94bb6046"
DATA = f"https://huggingface.co/datasets/google/fleurs/resolve/{REVISION}/data/ar_eg"
API = "http://127.0.0.1:18181"
TOKEN = os.environ["TICKET_API_TOKEN"]


def edit_distance(reference, hypothesis):
    last = list(range(len(hypothesis) + 1))
    for i, word in enumerate(reference, 1):
        row = [i]
        for j, actual in enumerate(hypothesis, 1):
            row.append(min(last[j] + 1, row[-1] + 1, last[j-1] + (word != actual)))
        last = row
    return last[-1]


def api(path, payload, key, token=TOKEN, method="POST", content_type="audio/wav"):
    request = Request(API + path, data=payload, method=method, headers={
        "Content-Type": content_type, "Idempotency-Key": key, "Authorization": "Bearer " + token})
    try:
        with urlopen(request, timeout=120) as response:
            return response.status, json.load(response)
    except HTTPError as error:
        return error.code, json.load(error)


def evaluate():
    router = Router()
    groups = json.loads(Path("evaluation.json").read_text(encoding="utf8"))
    cases = [{"input": phrase, "label": label, "predicted": router.route(phrase)["destination"]}
             for label, phrases in groups.items() for phrase in phrases]
    audio = []
    with tempfile.TemporaryDirectory() as tmp:
        tmp = Path(tmp)
        for remote, name in [("test.tsv", "test.tsv"), ("audio/test.tar.gz", "audio.tgz")]:
            subprocess.run(["curl", "-fsSL", "--retry", "4", "--retry-all-errors", DATA+"/"+remote,
                            "-o", str(tmp/name)], check=True)
        with (tmp / "test.tsv").open(encoding="utf8") as labels:
            references = {row[1]: row[3] for row in csv.reader(labels, delimiter="\t") if len(row) >= 4}
        with tarfile.open(tmp / "audio.tgz") as archive:
            clips = sorted((m for m in archive if m.isfile() and Path(m.name).name in references), key=lambda m:m.name)[:3]
            assert len(clips) == 3
            for member in clips:
                name = Path(member.name).name
                original = archive.extractfile(member).read()
                wav = tmp / "sample.wav"
                subprocess.run(["ffmpeg","-v","error","-y","-i","pipe:0","-ar","16000","-ac","1","-c:a","pcm_s16le",str(wav)],
                               input=original, check=True)
                payload = wav.read_bytes()
                status, result = api("/tickets", payload, name)
                assert status == 200 and result["transcript"].strip(), result
                status, replay = api("/tickets", payload, name)
                assert status == 200 and replay["id"] == result["id"]
                assert api("/tickets", b"changed", name)[0] == 409
                assert api("/tickets", payload, name, token="incorrect")[0] == 401
                assert api("/tickets", b"broken", "garbled")[0] == 422
                status, reviewed = api("/tickets/" + result["id"], b'{"destination":"account"}', name,
                                       method="PATCH", content_type="application/json")
                assert status == 200 and reviewed["reviewed"] and reviewed["destination"] == "account"
                status, persisted = api("/tickets/" + result["id"], None, name, method="GET")
                assert status == 200 and persisted["destination"] == "account"
                status, queue = api("/review-queue", None, name, method="GET")
                assert status == 200 and all(row["id"] != result["id"] for row in queue["tickets"])
                ref = normalize(references[name]).split()
                distance = edit_distance(ref, normalize(result["transcript"]).split())
                audio.append({"file": name, "word_errors": distance, "reference_words": len(ref),
                              "transcript": result["transcript"], "reference": references[name], "asr_ms": result["asr_ms"]})
    report = {"asr": {"source":"Google FLEURS ar_eg test (CC BY 4.0)", "revision":REVISION,
                      "model":os.environ.get("WHISPER_MODEL","small"), "clips":audio,
                      "normalized_wer":sum(x["word_errors"] for x in audio)/sum(x["reference_words"] for x in audio)},
              "routing":{"correct":sum(c["label"] == c["predicted"] for c in cases),"total":len(cases),"cases":cases}}
    Path("voice-evaluation.json").write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf8")
    print("VOICE_EVIDENCE", json.dumps({"clips":len(audio),"wer":report["asr"]["normalized_wer"],
          "intent_correct":report["routing"]["correct"],"intent_total":len(cases)}))
    assert report["routing"]["correct"] >= 10, report["routing"]


if __name__ == "__main__":
    evaluate()
