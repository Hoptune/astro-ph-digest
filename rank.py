"""Private reranker with SPECTER2 (fallback SPECTER), persistent embedding cache,
owner author affinity, fractional featured tiers, and uncapped cross-field parity.

Never commit private inputs (votes, follows, embedding caches) to the public repository.
"""
import argparse
import hashlib
import json
import math
import re
import unicodedata
from pathlib import Path

SPECTER2_BASE = "allenai/specter2_base"
SPECTER2_ADAPTER = "allenai/specter2"
FALLBACK_MODEL = "sentence-transformers/allenai-specter"
FEATURED_FRACTION = 0.05


def key(s):
    return " ".join(unicodedata.normalize("NFKC", s).casefold().split())


def pid(s):
    return re.sub(r"v\d+$", "", str(s))


def featured_count(n):
    return (n + 19) // 20


def authors(p):
    return {key(a) for a in p.get("authors", []) if a}


def text(p):
    return p["title"] + " [SEP] " + p["abstract"]


def text_hash(p):
    return hashlib.sha256(text(p).encode("utf-8")).hexdigest()[:16]


def _dot(a, b):
    return sum(float(x) * float(y) for x, y in zip(a, b))


def _normalize(vec):
    norm = math.sqrt(sum(float(x) * float(x) for x in vec))
    if norm <= 0:
        return [0.0 for _ in vec]
    return [float(x) / norm for x in vec]


def affinity(vector, neighbors, votes):
    def signal(xs):
        top = sorted(xs, reverse=True)[:3]
        return sum(max(0.0, (x - 0.4) / 0.6) for x in top) / (len(top) + 2)

    pos, neg = [], []
    for v, r in zip(neighbors, votes):
        sim = max(0.0, min(1.0, _dot(vector, v)))
        (pos if r == 1 else neg).append(sim)
    return max(0.0, min(10.0, 5.0 + 5.0 * (signal(pos) - signal(neg))))


def author_score(p, history, votes, follows):
    scores = []
    for a in authors(p):
        evidence = [
            v / max(1.0, math.sqrt(len(authors(h))))
            for h, v in zip(history, votes)
            if a in authors(h)
        ]
        score = 5.0 + 4.0 * (a in follows) + 4.0 * sum(evidence) / (len(evidence) + 4.0)
        if score != 5.0:
            scores.append(max(0.0, min(10.0, score)))
    return max(scores, key=lambda x: (abs(x - 5.0), x)) if scores else 5.0


def component(p, k):
    x = float(p[k])
    if not math.isfinite(x) or not 0.0 <= x <= 10.0:
        raise ValueError(k + " must be in [0,10]")
    return x


class Specter2Encoder:
    """Loads allenai/specter2_base + proximity adapter, falling back to allenai-specter."""

    def __init__(self):
        self.model_name = None
        self._mode = None
        self._model = None
        self._tokenizer = None
        try:
            import torch
            from transformers import AutoTokenizer
            from adapters import AutoAdapterModel

            self._torch = torch
            self._tokenizer = AutoTokenizer.from_pretrained(SPECTER2_BASE)
            model = AutoAdapterModel.from_pretrained(SPECTER2_BASE)
            model.load_adapter(SPECTER2_ADAPTER, source="hf", load_as="proximity", set_active=True)
            model.eval()
            self._model = model
            self._mode = "specter2"
            self.model_name = f"{SPECTER2_BASE}+{SPECTER2_ADAPTER}"
        except Exception:
            from sentence_transformers import SentenceTransformer

            self._model = SentenceTransformer(FALLBACK_MODEL)
            self._mode = "sentence_transformers"
            self.model_name = FALLBACK_MODEL

    def encode(self, texts, normalize_embeddings=True):
        if self._mode == "specter2":
            out = []
            for start in range(0, len(texts), 16):
                batch = texts[start : start + 16]
                inputs = self._tokenizer(
                    batch,
                    padding=True,
                    truncation=True,
                    return_tensors="pt",
                    return_token_type_ids=False,
                    max_length=512,
                )
                with self._torch.no_grad():
                    emb = self._model(**inputs).last_hidden_state[:, 0, :].cpu().tolist()
                out.extend(_normalize(v) if normalize_embeddings else v for v in emb)
            return out
        vecs = self._model.encode(texts, normalize_embeddings=normalize_embeddings)
        return [list(map(float, v)) for v in vecs]


def load_cache(path):
    if path is None or not Path(path).is_file():
        return {"model": None, "vectors": {}}
    try:
        data = json.loads(Path(path).read_text(encoding="utf-8"))
        if isinstance(data, dict) and isinstance(data.get("vectors"), dict):
            return data
    except (ValueError, OSError):
        pass
    return {"model": None, "vectors": {}}


def save_cache(path, cache):
    if path is None:
        return
    p = Path(path)
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_suffix(".tmp")
    tmp.write_text(json.dumps(cache, separators=(",", ":")), encoding="utf-8")
    tmp.replace(p)


def _encode_with_cache(papers, model, cache):
    model_name = getattr(model, "model_name", None) or type(model).__name__
    if cache.get("model") != model_name:
        cache["model"] = model_name
        cache["vectors"] = {}
    vectors = cache["vectors"]
    missing_papers = []
    for p in papers:
        cid = pid(p["id"])
        h = text_hash(p)
        entry = vectors.get(cid)
        if not (isinstance(entry, dict) and entry.get("h") == h and isinstance(entry.get("v"), list)):
            missing_papers.append(p)
    if missing_papers:
        encoded = model.encode([text(p) for p in missing_papers], normalize_embeddings=True)
        for p, vec in zip(missing_papers, encoded):
            vec_list = [round(float(x), 5) for x in _normalize(list(vec))]
            vectors[pid(p["id"])] = {"h": text_hash(p), "v": vec_list}
    return {pid(p["id"]): vectors[pid(p["id"])]["v"] for p in papers}, model_name


def rerank(report, history, votes, follows, model=None, cache_path=None, allow_model_load=True):
    papers = report["papers"]
    active = {pid(k): v for k, v in votes.items() if type(v) is int and v in (-1, 1)}
    rated = [p for k, p in {pid(h["id"]): h for h in history}.items() if k in active]
    follows_set = {key(a) for a in follows}
    usable = [p for p in rated if p.get("abstract")]
    current = [p for p in papers if p.get("abstract")]
    sims = {}
    encoder_name = None
    embedding_note = None

    if usable and current:
        encoder = model
        if encoder is None and allow_model_load:
            try:
                encoder = Specter2Encoder()
            except Exception as exc:
                embedding_note = f"neural embeddings unavailable ({type(exc).__name__})"
                encoder = None
        if encoder is not None:
            cache = load_cache(cache_path)
            vec_map, encoder_name = _encode_with_cache(usable + current, encoder, cache)
            save_cache(cache_path, cache)
            for p in current:
                cid = pid(p["id"])
                neighbors = [
                    (vec_map[pid(h["id"])], active[pid(h["id"])])
                    for h in usable
                    if pid(h["id"]) != cid and pid(h["id"]) in vec_map
                ]
                if neighbors:
                    sims[p["id"]] = affinity(
                        vec_map[cid],
                        [v for v, _ in neighbors],
                        [r for _, r in neighbors],
                    )
    elif not usable:
        embedding_note = "no rated historical abstracts matched"

    has_feedback = bool(active or follows_set)
    for p in papers:
        t, n, u = [component(p, k) for k in ("topic_score", "novelty_score", "usefulness_score")]
        eligible = [h for h in rated if pid(h["id"]) != pid(p["id"])]
        a = author_score(p, eligible, [active[pid(h["id"])] for h in eligible], follows_set)
        e = sims.get(p["id"], t)
        core = 0.35 * t + 0.25 * e + 0.20 * a + 0.10 * n + 0.10 * u
        final = core
        if p.get("accessibility_score") is not None:
            acc = component(p, "accessibility_score")
            if n >= 8.0:
                cross = 0.55 * n + 0.25 * acc + 0.20 * a
                final = max(core, cross)
        p["score"] = round(final, 2)

    papers.sort(key=lambda p: (-p["score"], pid(p["id"])))
    n_featured = featured_count(len(papers))
    for i, p in enumerate(papers):
        p["editorial_tier"] = "featured" if i < n_featured else "high" if p["score"] >= 7.5 else "standard"
    report["top_recommendations"] = [p["id"] for p in papers[:n_featured]]
    if sims:
        label = "SPECTER2" if encoder_name and "specter2" in encoder_name.lower() else "SPECTER"
        report["ranking_method"] = f"{label} hybrid (topic, embeddings, private author affinity, novelty, usefulness; uncapped cross-field parity)"
    elif has_feedback:
        detail = f"; {embedding_note}" if embedding_note else ""
        report["ranking_method"] = f"Topic, private author affinity, and uncapped cross-field parity{detail}"
    else:
        report["ranking_method"] = "Shared editorial rubric v2.0 (core + uncapped cross-field parity); neutral author prior; no embedding feedback"
    return report


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    for x in ("draft", "history", "votes", "follows", "output"):
        ap.add_argument(x)
    ap.add_argument("--cache", type=Path, help="Optional private embedding cache JSON")
    ap.add_argument("--no-embeddings", action="store_true", help="Skip loading neural encoder")
    a = ap.parse_args()
    read = lambda f: json.loads(Path(f).read_text(encoding="utf-8"))
    result = rerank(
        read(a.draft),
        read(a.history),
        read(a.votes),
        read(a.follows),
        cache_path=a.cache,
        allow_model_load=not a.no_embeddings,
    )
    Path(a.output).write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
