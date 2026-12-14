from dataclasses import dataclass
import math
import re
from threading import Lock

import numpy as np
from sklearn.feature_extraction.text import TfidfVectorizer
from vaderSentiment.vaderSentiment import SentimentIntensityAnalyzer

from app.core.config import Settings
from app.models.schemas import AudioSignals, GamingEvent, MomentCategory, SocialMediaContent

CATEGORY_PROTOTYPES: dict[MomentCategory, list[str]] = {
    "interesting": [
        "surprising fact counterintuitive insight mind blowing revelation unexpected discovery",
        "did you know here is the weird part nobody realizes why this actually happens",
        "fascinating story secret behind how things turned out completely differently",
    ],
    "funny": [
        "hilarious joke comedy funny story laughing witty banter ridiculous mistake",
        "so embarrassing couldn't stop laughing sarcasm punchline comedy moment",
        "absurd situation humorous reaction playful teasing funny misunderstanding",
    ],
    "important": [
        "critical decision main takeaway key conclusion serious warning essential point",
        "most important thing to remember strategic impact major announcement",
        "fundamental argument core thesis real world consequences big picture",
    ],
    "motivational": [
        "never give up overcome failure build discipline mindset shift achieve your goals",
        "inspiring lesson hard work resilience courage confidence believe in yourself",
        "how to keep going when everything feels impossible stay consistent and win",
    ],
    "educational": [
        "step by step explanation how it works clear tutorial practical framework lesson",
        "let me break down the concept definition three principles to understand",
        "science engineering history coding method example showing why it works",
    ],
    "engaging": [
        "wait until you hear what happened next dramatic turning point unforgettable moment",
        "imagine this scenario big question everyone asks captivating story hook",
        "bold claim honest truth relatable struggle gripping conversation highlight",
    ],
}

HOOK_PATTERNS = [
    r"\b(here'?s why|here is why|the secret|nobody tells you|truth is|wait until|stop doing)\b",
    r"\b(three|3|five|5|two|2|top|biggest|best|worst)\s+(things|reasons|mistakes|ways|lessons|rules|secrets)\b",
    r"\b(why do|how do|how to|what if|have you ever|did you know|imagine)\b",
    r"\b(but actually|however|turned out|plot twist|the problem is|the crazy part)\b",
]

HUMOR_LEXICON = {
    "funny", "laugh", "laughing", "hilarious", "joke", "kidding", "ridiculous",
    "absurd", "awkward", "embarrassing", "sarcasm", "comedy", "crazy", "insane",
    "haha", "lol", "wait what", "no way", "bro",
}

MOTIVATION_LEXICON = {
    "achieve", "success", "discipline", "mindset", "courage", "consistency", "overcome",
    "failure", "believe", "focus", "growth", "purpose", "dream", "strength", "resilience",
    "start today", "keep going", "never quit", "improve", "confidence",
}

EDUCATION_LEXICON = {
    "because", "example", "means", "works", "step", "principle", "method", "framework",
    "reason", "algorithm", "process", "explain", "definition", "research", "study",
    "percent", "data", "first", "second", "third", "learn", "understand",
}

IMPORTANT_LEXICON = {
    "critical", "essential", "important", "key", "conclusion", "takeaway", "decision",
    "impact", "strategy", "future", "risk", "problem", "solution", "priority", "matter",
    "fundamental", "warning", "remember", "ultimately",
}

GAMING_EVENT_PROTOTYPES: dict[GamingEvent, str] = {
    "epic_kill_clutch": "insane headshot clutch 1v4 squad wipe sniper kill victory booyah eliminate last player",
    "funny_gameplay": "hilarious gameplay glitch fail funny prank laughing out loud ridiculous teammate moment",
    "unexpected_accident": "wait what happened accident fell off cliff missed jump ruined mission didn't see that coming",
    "explosion_destruction": "huge explosion boom rocket launcher blew up grenade destroyed everything fire blast",
    "police_chase_escape": "five stars police chase cops escaping helicopter sirens getaway car high speed",
    "vehicle_crash": "car crash flipped truck slammed into wall stunt jump bike wreck collided",
    "streamer_reaction": "omg no way chat look at that streamer screaming jumping reacting shocked face",
    "rage_moment": "rage quit furious screaming broken controller unfair campers cheater why did that happen",
    "surprising_discovery": "secret easter egg hidden room rare loot diamond treasure found mystery spot",
    "interesting_conversation": "funny argument teammate debate story chatting squad conversation opinion",
    "epic_sequence": "nonstop action intense combat combo stunt sequence high speed chase gameplay",
    "unexpected_ending": "wait until the end plot twist last second betrayal clutch win surprise ending",
}

GAMING_EVENT_LEXICONS: dict[GamingEvent, set[str]] = {
    "epic_kill_clutch": {"clutch", "headshot", "wipe", "squad", "1v4", "1v3", "1v2", "kill", "booyah", "snipe", "sniper", "ace", "win", "clutching", "revive", "knocked"},
    "funny_gameplay": {"glitch", "bug", "ragdoll", "prank", "troll", "fail", "haha", "lol", "funny", "clown", "meme"},
    "unexpected_accident": {"accident", "oops", "fell", "missed", "wrong", "trap", "wait what", "how did", "messed up"},
    "explosion_destruction": {"boom", "explode", "explosion", "rpg", "grenade", "c4", "tnt", "creeper", "blown up", "blast", "missile"},
    "police_chase_escape": {"cops", "police", "wanted", "stars", "siren", "chase", "escaped", "escape", "chopper", "fbi", "swat"},
    "vehicle_crash": {"crash", "car", "bike", "drift", "flipped", "rammed", "hit", "truck", "jet", "plane", "oppressor", "ramp"},
    "streamer_reaction": {"chat", "omg", "no way", "bro", "look at", "seriously", "insane", "what just happened"},
    "rage_moment": {"rage", "camper", "hack", "hacker", "lag", "unfair", "hate", "trash", "why", "stupid", "broken"},
    "surprising_discovery": {"secret", "hidden", "easter egg", "found", "rare", "diamond", "portal", "loot", "treasure", "legendary"},
    "interesting_conversation": {"think", "imagine", "reason", "actually", "listen", "story", "opinion", "talk", "agree"},
    "epic_sequence": {"combo", "chase", "fight", "battle", "intense", "rush", "push", "action", "fast"},
    "unexpected_ending": {"twist", "ending", "last second", "sudden", "Wait", "until the end", "betrayed", "surprise"},
}

GAMING_EVENT_LABELS: dict[GamingEvent, str] = {
    "epic_kill_clutch": "Epic Kill / Clutch",
    "funny_gameplay": "Funny Gameplay",
    "unexpected_accident": "Unexpected Accident",
    "explosion_destruction": "Explosion & Destruction",
    "police_chase_escape": "Police Chase & Escape",
    "vehicle_crash": "Vehicle Crash",
    "streamer_reaction": "Streamer Reaction",
    "rage_moment": "Rage Moment",
    "surprising_discovery": "Surprising Discovery",
    "interesting_conversation": "Interesting Conversation",
    "epic_sequence": "Epic Gameplay Sequence",
    "unexpected_ending": "Unexpected Ending",
    "general_highlight": "Highlight Moment",
}

GAME_TITLE_PATTERNS: list[tuple[str, tuple[str, ...]]] = [
    ("GTA 6", ("gta 6", "gta vi", "grand theft auto 6", "grand theft auto vi", "leonida", "lucia", "vice city")),
    ("GTA V", ("gta 5", "gta v", "gta online", "grand theft auto 5", "los santos", "franklin", "trevor", "oppressor", "heist")),
    ("Free Fire", ("free fire", "freefire", "booyah", "gloo wall", "bermuda", "alok", "awm", "clash squad")),
    ("Minecraft", ("minecraft", "creeper", "nether", "ender dragon", "enderman", "redstone", "bedrock", "pickaxe", "villager")),
]

STOPWORDS = {
    "a", "an", "the", "and", "or", "but", "if", "so", "yet", "for", "nor", "of", "on", "in",
    "to", "at", "by", "from", "with", "about", "as", "into", "like", "through", "after", "over",
    "is", "am", "are", "was", "were", "be", "been", "being", "have", "has", "had", "do", "does",
    "did", "will", "would", "could", "should", "can", "may", "might", "must", "that", "this",
    "these", "those", "it", "its", "it's", "i", "you", "we", "they", "he", "she", "me", "my",
    "your", "our", "their", "just", "really", "very", "actually", "basically", "literally",
    "um", "uh", "well", "yeah", "right", "okay", "ok", "know", "mean", "think", "going", "got",
}


def detect_game_title(full_text: str, project_title: str = "") -> str | None:
    """Identify specific supported games (GTA 6, GTA V, Free Fire, Minecraft) or Gaming context."""
    combined = f"{project_title} {full_text}".lower()
    for game_name, terms in GAME_TITLE_PATTERNS:
        if any(term in combined for term in terms):
            return game_name
    generic_gaming_hits = sum(
        1
        for kw in ("gameplay", "game", "kill", "clutch", "spawn", "loot", "squad", "boss", "lobby", "ranked", "stream")
        if kw in combined
    )
    return "Gaming" if generic_gaming_hits >= 2 else None


@dataclass
class NlpWindowEvaluation:
    nlp_score: float
    hook_score: float
    primary_category: MomentCategory
    secondary_categories: list[MomentCategory]
    category_scores: dict[MomentCategory, float]
    title: str
    embedding: np.ndarray | None
    detected_game: str | None = None
    gaming_event_scores: dict[GamingEvent, float] | None = None
    unexpectedness_text_score: float = 40.0
    sentiment_intensity: float = 40.0
    top_terms: list[str] | None = None


_embedder_cache: dict[str, object] = {}
_embedder_lock = Lock()
_vader = SentimentIntensityAnalyzer()


def get_sentence_embedder(model_name: str):
    """Load and cache the SentenceTransformer model with local-cache fallback."""
    from sentence_transformers import SentenceTransformer

    with _embedder_lock:
        if model_name not in _embedder_cache:
            try:
                _embedder_cache[model_name] = SentenceTransformer(model_name, local_files_only=True)
            except Exception:
                _embedder_cache[model_name] = SentenceTransformer(model_name)
        return _embedder_cache[model_name]


def _count_lexicon_hits(text_lower: str, words_set: set[str], lexicon: set[str]) -> int:
    hits = 0
    for term in lexicon:
        if " " in term:
            if term in text_lower:
                hits += 1
        elif term in words_set:
            hits += 1
    return hits


def _compute_hook_score(text: str) -> float:
    sentences = [s.strip() for s in re.split(r"(?<=[.!?])\s+", text) if s.strip()]
    opening = sentences[0] if sentences else text[:120]
    opening_lower = opening.lower()

    score = 32.0
    if "?" in opening:
        score += 24.0
    elif "?" in text:
        score += 10.0

    pattern_hits = sum(1 for pat in HOOK_PATTERNS if re.search(pat, text.lower()))
    score += min(28.0, pattern_hits * 14.0)

    if re.search(r"\b\d+\b", opening):
        score += 10.0

    vader_open = _vader.polarity_scores(opening)
    score += min(18.0, abs(vader_open["compound"]) * 22.0)

    if "!" in opening:
        score += 6.0

    word_count = len(opening.split())
    if 4 <= word_count <= 16:
        score += 8.0

    return round(min(100.0, max(10.0, score)), 2)


def generate_clip_title(text: str, category: MomentCategory, top_terms: list[str]) -> str:
    """Create a concise, context-preserving headline directly from the clip transcript."""
    cleaned = re.sub(r"\b(um+|uh+|you know|i mean|sort of|kind of)\b", "", text, flags=re.IGNORECASE)
    cleaned = re.sub(r"\s+", " ", cleaned).strip()
    sentences = [s.strip() for s in re.split(r"(?<=[.!?])\s+", cleaned) if len(s.strip().split()) >= 4]

    # Prefer a sharp opening question or punchy sentence if it fits cleanly
    chosen: str | None = None
    for s in sentences:
        words = s.split()
        if "?" in s and 4 <= len(words) <= 11:
            chosen = s
            break
    if chosen is None and sentences:
        # Pick the sentence containing the highest count of salient topic keywords
        top_set = {t.lower() for t in top_terms}
        chosen = max(
            sentences,
            key=lambda s: sum(1 for w in re.findall(r"[a-zA-Z]+", s.lower()) if w in top_set)
            + (1.5 if "?" in s or "!" in s else 0.0),
        )

    if chosen:
        words = chosen.rstrip(".").split()
        if len(words) > 10:
            # Trim leading filler clause if comma-separated
            parts = [p.strip() for p in re.split(r"[,;:]", chosen) if len(p.strip().split()) >= 4]
            if parts:
                best_part = max(parts, key=lambda p: len(p.split()) if len(p.split()) <= 10 else 0)
                words = best_part.split()
        words = words[:9]
        raw_title = " ".join(words).strip(" ,;:-")
        if raw_title:
            # Smart title casing keeping short articles/prepositions lowercase except first word
            formatted = []
            for idx, w in enumerate(raw_title.split()):
                if idx > 0 and w.lower() in {"a", "an", "the", "and", "or", "of", "in", "on", "to", "for", "with"}:
                    formatted.append(w.lower())
                elif w.isupper() and len(w) > 1:
                    formatted.append(w)
                else:
                    formatted.append(w[0].upper() + w[1:])
            title = " ".join(formatted)
            if len(title) >= 8:
                return title[:120]

    if top_terms:
        joined = " ".join(t.capitalize() for t in top_terms[:4])
        prefix = {
            "interesting": "Insight on",
            "funny": "Funny Moment:",
            "important": "Key Point:",
            "motivational": "Mindset Shift:",
            "educational": "How to Master",
            "engaging": "Highlight:",
        }[category]
        return f"{prefix} {joined}"[:120]

    return f"{category.capitalize()} Moment Highlight"


def evaluate_candidates_nlp(
    candidate_texts: list[str],
    full_transcript_text: str,
    settings: Settings,
    project_title: str = "",
) -> list[NlpWindowEvaluation]:
    """Evaluate candidate transcripts for general categories, gaming events, hooks, and surprise."""
    if not candidate_texts:
        return []

    detected_game = detect_game_title(full_transcript_text, project_title)

    # 1. TF-IDF topic centrality over all candidates
    vectorizer = TfidfVectorizer(stop_words="english", max_features=400, ngram_range=(1, 2))
    try:
        tfidf_matrix = vectorizer.fit_transform([full_transcript_text, *candidate_texts])
        feature_names = vectorizer.get_feature_names_out()
        doc_vec = tfidf_matrix[0].toarray()[0]
        cand_vecs = tfidf_matrix[1:].toarray()
    except ValueError:
        feature_names = np.array([])
        doc_vec = np.array([])
        cand_vecs = np.zeros((len(candidate_texts), 1))

    # 2. Transformer semantic embeddings (real SentenceTransformer model)
    embedder = get_sentence_embedder(settings.nlp_embedding_model)
    cand_embeddings = embedder.encode(candidate_texts, normalize_embeddings=True, show_progress_bar=False)

    proto_categories: list[MomentCategory] = list(CATEGORY_PROTOTYPES.keys())
    proto_texts: list[str] = []
    proto_owners: list[MomentCategory] = []
    for cat, anchors in CATEGORY_PROTOTYPES.items():
        for anchor in anchors:
            proto_texts.append(anchor)
            proto_owners.append(cat)

    gaming_keys: list[GamingEvent] = list(GAMING_EVENT_PROTOTYPES.keys())
    gaming_texts = [GAMING_EVENT_PROTOTYPES[k] for k in gaming_keys]

    all_proto_embeddings = embedder.encode(
        [*proto_texts, *gaming_texts],
        normalize_embeddings=True,
        show_progress_bar=False,
    )
    proto_embeddings = all_proto_embeddings[: len(proto_texts)]
    gaming_embeddings = all_proto_embeddings[len(proto_texts) :]

    sim_matrix = np.matmul(cand_embeddings, proto_embeddings.T)
    gaming_sim_matrix = np.matmul(cand_embeddings, gaming_embeddings.T)

    evaluations: list[NlpWindowEvaluation] = []
    for idx, text in enumerate(candidate_texts):
        tokens = re.findall(r"[a-zA-Z0-9']+", text.lower())
        words_set = set(tokens)
        content_words = [t for t in tokens if t not in STOPWORDS and len(t) > 2]
        lexical_diversity = len(set(content_words)) / max(1, len(content_words))
        info_density = len(content_words) / max(1, len(tokens))

        # Semantic similarity per category (max + mean over anchors)
        cat_scores: dict[MomentCategory, float] = {}
        for cat in proto_categories:
            cols = [c_i for c_i, owner in enumerate(proto_owners) if owner == cat]
            sims = sim_matrix[idx, cols]
            semantic_val = float(0.65 * np.max(sims) + 0.35 * np.mean(sims))
            base_cat = min(100.0, max(5.0, (semantic_val + 0.08) * 155.0))
            cat_scores[cat] = base_cat

        text_lower = text.lower()
        sentiment = _vader.polarity_scores(text)
        compound_abs = abs(sentiment["compound"])

        # Gaming event semantic + domain lexicon scoring
        gaming_scores: dict[GamingEvent, float] = {}
        for g_idx, g_key in enumerate(gaming_keys):
            g_sim = float(gaming_sim_matrix[idx, g_idx])
            g_lex = _count_lexicon_hits(text_lower, words_set, GAMING_EVENT_LEXICONS.get(g_key, set()))
            g_base = min(100.0, max(5.0, (g_sim + 0.06) * 145.0 + g_lex * 11.0))
            gaming_scores[g_key] = round(g_base, 2)

        # Lexical & sentiment signals per general category
        humor_hits = _count_lexicon_hits(text_lower, words_set, HUMOR_LEXICON)
        motiv_hits = _count_lexicon_hits(text_lower, words_set, MOTIVATION_LEXICON)
        edu_hits = _count_lexicon_hits(text_lower, words_set, EDUCATION_LEXICON)
        imp_hits = _count_lexicon_hits(text_lower, words_set, IMPORTANT_LEXICON)

        # Sentiment shift inside the window (arc between first and second half)
        mid = max(1, len(text) // 2)
        arc_delta = abs(
            _vader.polarity_scores(text[:mid])["compound"]
            - _vader.polarity_scores(text[mid:])["compound"]
        )

        # Topic centrality from TF-IDF cosine with full transcript
        if doc_vec.size > 0 and cand_vecs.shape[1] == doc_vec.size:
            c_vec = cand_vecs[idx]
            denom = (np.linalg.norm(doc_vec) * np.linalg.norm(c_vec)) + 1e-8
            centrality = float(np.dot(doc_vec, c_vec) / denom)
            top_indices = np.argsort(c_vec)[::-1][:6]
            top_terms = [str(feature_names[ti]) for ti in top_indices if c_vec[ti] > 0]
        else:
            centrality = 0.2
            top_terms = content_words[:5]

        hook_score = _compute_hook_score(text)

        cat_scores["funny"] = min(100.0, cat_scores["funny"] + humor_hits * 9.5 + max(0.0, sentiment["pos"] * 18.0))
        cat_scores["motivational"] = min(100.0, cat_scores["motivational"] + motiv_hits * 8.5 + max(0.0, sentiment["compound"] * 15.0))
        cat_scores["educational"] = min(100.0, cat_scores["educational"] + edu_hits * 7.5 + info_density * 14.0)
        cat_scores["important"] = min(100.0, cat_scores["important"] + imp_hits * 8.5 + centrality * 25.0)
        cat_scores["interesting"] = min(100.0, cat_scores["interesting"] + lexical_diversity * 14.0 + (12.0 if "?" in text else 0.0))
        cat_scores["engaging"] = min(100.0, cat_scores["engaging"] + arc_delta * 18.0 + compound_abs * 14.0 + hook_score * 0.16)

        sorted_cats = sorted(cat_scores.items(), key=lambda item: item[1], reverse=True)
        primary_category = sorted_cats[0][0]
        secondary_categories = [c for c, s in sorted_cats[1:3] if s >= sorted_cats[0][1] - 12.0]

        top_cat_val = sorted_cats[0][1]
        nlp_raw = (
            0.48 * top_cat_val
            + 0.20 * min(100.0, centrality * 135.0)
            + 0.16 * min(100.0, (compound_abs * 55.0 + arc_delta * 45.0))
            + 0.16 * min(100.0, (lexical_diversity * 65.0 + info_density * 55.0))
        )
        word_count = len(tokens)
        if word_count < 16:
            nlp_raw *= max(0.45, word_count / 16.0)
        elif word_count > 85:
            nlp_raw *= math.exp(-0.004 * (word_count - 85))

        surprise_hits = sum(
            1
            for pat in (r"\b(wait|what|no way|unexpected|actually|suddenly|plot twist|oops|omg|how)\b",)
            if re.search(pat, text_lower)
        )
        unexpectedness_text = round(
            min(100.0, max(12.0, 28.0 + arc_delta * 38.0 + surprise_hits * 18.0 + (10.0 if "?" in text else 0.0))),
            2,
        )
        sentiment_intensity = round(min(100.0, max(12.0, 25.0 + compound_abs * 52.0 + humor_hits * 6.0)), 2)

        nlp_score = round(min(100.0, max(8.0, nlp_raw)), 2)
        title = generate_clip_title(text, primary_category, top_terms)

        evaluations.append(
            NlpWindowEvaluation(
                nlp_score=nlp_score,
                hook_score=hook_score,
                primary_category=primary_category,
                secondary_categories=secondary_categories,
                category_scores={k: round(v, 2) for k, v in cat_scores.items()},
                title=title,
                embedding=cand_embeddings[idx],
                detected_game=detected_game,
                gaming_event_scores=gaming_scores,
                unexpectedness_text_score=unexpectedness_text,
                sentiment_intensity=sentiment_intensity,
                top_terms=top_terms[:5],
            )
        )

    return evaluations


def classify_gaming_event(
    nlp_event_scores: dict[GamingEvent, float] | None,
    audio_signals: AudioSignals,
    visual_surprise_score: float,
    detected_game: str | None,
) -> tuple[GamingEvent, list[GamingEvent]]:
    """Fuse NLP semantics with audio & visual dynamics to identify the dominant gaming event."""
    if not nlp_event_scores:
        return "general_highlight", []

    fused: dict[GamingEvent, float] = dict(nlp_event_scores)
    fused["explosion_destruction"] = min(
        100.0, fused.get("explosion_destruction", 15.0) + 0.25 * audio_signals.unexpected_sound_score + 0.20 * visual_surprise_score
    )
    fused["vehicle_crash"] = min(
        100.0, fused.get("vehicle_crash", 15.0) + 0.20 * audio_signals.unexpected_sound_score + 0.18 * visual_surprise_score
    )
    fused["rage_moment"] = min(
        100.0, fused.get("rage_moment", 15.0) + 0.30 * audio_signals.shouting_intensity + 0.12 * audio_signals.excited_reaction_score
    )
    fused["streamer_reaction"] = min(
        100.0, fused.get("streamer_reaction", 15.0) + 0.25 * audio_signals.excited_reaction_score + 0.15 * audio_signals.laughter_score
    )
    fused["funny_gameplay"] = min(
        100.0, fused.get("funny_gameplay", 15.0) + 0.28 * audio_signals.laughter_score
    )
    fused["epic_kill_clutch"] = min(
        100.0, fused.get("epic_kill_clutch", 15.0) + 0.22 * audio_signals.excited_reaction_score
    )
    fused["unexpected_accident"] = min(
        100.0, fused.get("unexpected_accident", 15.0) + 0.20 * audio_signals.unexpected_sound_score
    )
    fused["interesting_conversation"] = min(
        100.0, fused.get("interesting_conversation", 15.0) + 0.25 * audio_signals.conversation_score
    )
    fused["epic_sequence"] = min(
        100.0, fused.get("epic_sequence", 15.0) + 0.20 * visual_surprise_score + 0.10 * audio_signals.excited_reaction_score
    )

    ranked = sorted(fused.items(), key=lambda kv: kv[1], reverse=True)
    top_ev, top_val = ranked[0]
    if detected_game is None and top_val < 48.0:
        return "general_highlight", [ev for ev, s in ranked[:2] if s >= 40.0]

    secondary = [ev for ev, score in ranked[1:3] if score >= max(36.0, top_val - 12.0)]
    return top_ev, secondary


def generate_clip_hooks(
    text: str,
    title: str,
    gaming_event: GamingEvent,
    detected_game: str | None,
    top_terms: list[str],
) -> tuple[str, list[str]]:
    """Generate concise, honest opening hooks grounded in actual clip content and detected event."""
    event_templates: dict[GamingEvent, list[str]] = {
        "epic_kill_clutch": [
            "HOW DID HE SURVIVE THIS CLUTCH?!",
            "WATCH THIS INSANE ENDING!",
            "NO ONE EXPECTED THAT CLUTCH PLAY!",
        ],
        "funny_gameplay": [
            "THIS MOMENT WENT SO WRONG 😂",
            "BRO DID NOT EXPECT THIS! 💀",
            "WAIT UNTIL YOU HEAR WHAT HAPPENED!",
        ],
        "unexpected_accident": [
            "BRO DID NOT EXPECT THIS! 💀",
            "IT WENT FROM 100 TO 0 IN ONE SECOND!",
            "WATCH WHAT HAPPENS RIGHT HERE!",
        ],
        "explosion_destruction": [
            "WAIT FOR THE MASSIVE EXPLOSION! 💥",
            "EVERYTHING BLEW UP OUT OF NOWHERE!",
            "DID NOT SEE THAT BLAST COMING!",
        ],
        "police_chase_escape": [
            "HOW DID HE ESCAPE THIS CHASE?! 🚨",
            "THE CRAZIEST GETAWAY MOMENT!",
            "WAIT FOR WHAT HAPPENS IN THIS CHASE!",
        ],
        "vehicle_crash": [
            "WAIT FOR THAT CRASH! 💥",
            "HE REALLY THOUGHT THAT LANDING WAS SAFE!",
            "THAT WENT OFF THE RAILS FAST!",
        ],
        "streamer_reaction": [
            "WAIT FOR HIS REAL REACTION! 😱",
            "BRO LOST IT RIGHT AFTER THIS!",
            "YOU CAN'T FAKE THAT REACTION!",
        ],
        "rage_moment": [
            "THE EXACT SECOND HE LOST IT 😂",
            "BRO WAS DONE AFTER THIS MOMENT!",
            "ANYONE WOULD RAGE AFTER THAT!",
        ],
        "surprising_discovery": [
            "MOST PLAYERS COMPLETELY MISS THIS!",
            "WAIT UNTIL HE FINDS THIS!",
            "DID YOU KNOW THIS WAS HIDDEN HERE?!",
        ],
        "interesting_conversation": [
            "LISTEN CLOSELY TO THIS TAKE 👇",
            "THIS CONVERSATION TOOK A WILD TURN!",
            "HE ACTUALLY MADE A GREAT POINT HERE!",
        ],
        "epic_sequence": [
            "DON'T BLINK DURING THIS SEQUENCE! 🔥",
            "PURE NONSTOP ACTION RIGHT HERE!",
            "WATCH HOW FAST THIS ESCALATED!",
        ],
        "unexpected_ending": [
            "THE MOST UNEXPECTED ENDING! 💀",
            "WAIT FOR WHAT HAPPENS AT THE END!",
            "NOBODY SAW THAT TWIST COMING!",
        ],
        "general_highlight": [
            "WAIT FOR WHAT HAPPENS NEXT!",
            "DON'T MISS THIS MOMENT 👇",
            "HERE'S THE PART EVERYONE REPLAYS!",
        ],
    }

    pool: list[str] = []
    if detected_game and detected_game != "Gaming":
        g_upper = detected_game.upper()
        ev_label = GAMING_EVENT_LABELS.get(gaming_event, "Moment").upper()
        pool.append(f"THIS {g_upper} {ev_label} IS CRAZY!")

    # Add content-derived hook if opening sentence is sharp
    first_sent = re.split(r"(?<=[.!?])\s+", text.strip())[0] if text.strip() else ""
    first_words = first_sent.split()
    if 3 <= len(first_words) <= 9 and ("?" in first_sent or "!" in first_sent):
        pool.append(first_sent.upper()[:72])

    pool.extend(event_templates.get(gaming_event, event_templates["general_highlight"]))

    if top_terms:
        clean_term = top_terms[0].upper()
        if len(clean_term) >= 3:
            pool.append(f"WAIT FOR THE {clean_term} MOMENT!")

    if title and len(title.split()) <= 8:
        pool.append(f"{title.upper()[:65]}!")

    deduped: list[str] = []
    seen_lower: set[str] = set()
    for item in pool:
        clean = re.sub(r"\s+", " ", item).strip()
        if clean and clean.lower() not in seen_lower:
            seen_lower.add(clean.lower())
            deduped.append(clean[:85])

    primary = deduped[0] if deduped else "WAIT FOR WHAT HAPPENS NEXT!"
    return primary, deduped[:5]


def generate_social_content(
    title: str,
    text: str,
    hook_text: str,
    gaming_event: GamingEvent,
    detected_game: str | None,
    category: MomentCategory,
    top_terms: list[str],
) -> SocialMediaContent:
    """Generate 5 YouTube Shorts titles, descriptions, Instagram caption, hashtags & category."""
    event_label = GAMING_EVENT_LABELS.get(gaming_event, "Highlight")
    game_prefix = f"{detected_game} " if detected_game and detected_game != "Gaming" else ""
    snippet = " ".join(text.strip().split()[:22]).rstrip(".,;:")

    candidate_titles = [
        f"{game_prefix}{title}".strip()[:95],
        f"{hook_text.title()[:62]} | {game_prefix}{event_label}"[:95],
        f"Wait Until The End: {title}"[:95],
        f"{game_prefix}Best {event_label} Moment"[:95] if detected_game else f"Unbelievable {category.title()} Moment: {title}"[:95],
        f"Why Everyone Is Talking About This {game_prefix}Clip"[:95],
    ]
    yt_titles: list[str] = []
    seen_t: set[str] = set()
    for t in candidate_titles:
        clean_t = re.sub(r"\s+", " ", t).strip()
        if clean_t and clean_t.lower() not in seen_t:
            seen_t.add(clean_t.lower())
            yt_titles.append(clean_t)
    while len(yt_titles) < 5:
        yt_titles.append(f"{title[:70]} (Part {len(yt_titles) + 1})")

    tag_candidates: list[str] = ["#Shorts", "#ViralClips"]
    if detected_game:
        compact_game = re.sub(r"[^A-Za-z0-9]", "", detected_game)
        if compact_game:
            tag_candidates.append(f"#{compact_game}")
        tag_candidates.append("#Gaming")
    ev_tag = re.sub(r"[^A-Za-z0-9]", "", event_label)
    if ev_tag:
        tag_candidates.append(f"#{ev_tag}")
    tag_candidates.append(f"#{category.capitalize()}")
    for term in top_terms[:3]:
        clean_tag = re.sub(r"[^A-Za-z0-9]", "", term.title())
        if len(clean_tag) >= 3:
            tag_candidates.append(f"#{clean_tag}")

    hashtags: list[str] = []
    for h in tag_candidates:
        if h not in hashtags:
            hashtags.append(h)

    tag_line = " ".join(hashtags[:8])
    yt_desc = (
        f"{hook_text}\n\n"
        f"{game_prefix}{event_label}: \"{snippet}...\"\n\n"
        f"{tag_line}"
    ).strip()

    ig_caption = (
        f"{hook_text} — {title}\n"
        f"Rate this {event_label.lower()} from 1 to 10! 👇\n\n"
        f"{tag_line}"
    )

    questions_by_event: dict[GamingEvent, str] = {
        "epic_kill_clutch": "Could you have pulled off this clutch? Drop 1–10 below!",
        "funny_gameplay": "What was the funniest part of this clip? 😂",
        "unexpected_accident": "Did you expect that to happen?!",
        "explosion_destruction": "How crazy was that explosion timing?!",
        "police_chase_escape": "Rate that getaway escape from 1 to 10!",
        "vehicle_crash": "Worst crash or best stunt save? Comment below!",
        "streamer_reaction": "Have you ever reacted like this on stream?",
        "rage_moment": "Valid rage or skill issue? Let's hear it 👇",
        "surprising_discovery": "Did you already know about this spot/secret?",
        "interesting_conversation": "Do you agree or disagree with this take?",
        "epic_sequence": "What's your favorite moment in this sequence?",
        "unexpected_ending": "Did you see that ending coming?!",
        "general_highlight": "What did you think of this moment? Share in the comments!",
    }

    if detected_game:
        suggested_cat = "Gaming"
    else:
        suggested_cat = {
            "funny": "Comedy",
            "educational": "Education",
            "important": "News & Politics",
            "motivational": "Howto & Style",
            "interesting": "Entertainment",
            "engaging": "Entertainment",
        }.get(category, "Entertainment")

    return SocialMediaContent(
        youtube_titles=yt_titles[:5],
        youtube_description=yt_desc,
        instagram_caption=ig_caption,
        hashtags=hashtags[:10],
        engagement_question=questions_by_event.get(gaming_event, questions_by_event["general_highlight"]),
        suggested_category=suggested_cat,
    )
