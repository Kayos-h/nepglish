"""Deterministic Nepali-to-English mapping helper for the local UI (v0.4.0).

This module is intentionally rule-based: a curated Nepali/English lexicon,
common multi-word phrase table, a small set of explicit postposition suffix
rules, and simple deterministic reordering rules for Nepali SOV clauses
(copula / finite verb movement and question-word fronting). It uses no model,
no network, no randomness, and no LLM calls, so the same input always produces
the exact same output.

Unknown words are never guessed: they are preserved verbatim and reported in
``EnglishTranslation.unmapped`` so the UI can show a subtle "kept as-is" badge.
Existing Latin words are preserved untouched when the English guard recognises
them; unresolved Latin words are also kept verbatim and flagged.

The helper is deliberately a preview/assistive mapping for the playground, not
a general-purpose machine translation system.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

from nepglish_norm.normalize import _is_english_word
from nepglish_norm.tokenizer import Token, tokenize
from nepglish_norm.water_context import WATER_CONTAINER_NOUNS, water_context_reason


@dataclass(frozen=True)
class EnglishTranslation:
    """Result of deterministic Nepali-to-English mapping.

    Attributes:
        text: Mapped English text (or preserved tokens when no mapping exists).
        unmapped: Unique source tokens kept verbatim, in first-seen order.
        unmapped_count: Total occurrences of unmapped/kept-as-is tokens.
        translated_words: Source Devanagari tokens mapped to English.
        english_words: Existing Latin tokens preserved as English.
    """

    text: str
    unmapped: tuple[str, ...]
    unmapped_count: int
    translated_words: int
    english_words: int


@dataclass(frozen=True)
class _Entry:
    """One lexicon entry: English text plus a coarse part-of-speech tag."""

    en: str
    pos: str = "word"


@dataclass(frozen=True)
class _Phrase:
    """One deterministic multi-word phrase mapping."""

    tokens: tuple[str, ...]
    en: str
    pos: str = "other"


@dataclass(frozen=True)
class _Chunk:
    """A translated clause chunk (English text + role tag)."""

    text: str
    pos: str


@dataclass
class _Counters:
    """Mutable counters used while translating one text."""

    translated: int = 0
    english: int = 0
    unmapped: int = 0


def _e(en: str, pos: str = "word") -> _Entry:
    """Short constructor for a lexicon entry."""
    return _Entry(en=en, pos=pos)


# ---------------------------------------------------------------------------
# Curated Nepali -> English lexicon (common words and grammar markers).
# POS tags used by the reorder rules: copula, verb, question, genitive,
# pronoun, noun, particle, word, question_copula (phrases only).
# ---------------------------------------------------------------------------
LEXICON: dict[str, _Entry] = {
    # Pronouns / possessives
    "म": _e("I", "pronoun"),
    "मलाई": _e("me", "pronoun"),
    "मेरो": _e("my", "pronoun"),
    "मेरा": _e("my", "pronoun"),
    "मेरी": _e("my", "pronoun"),
    "मैले": _e("I", "pronoun"),
    "मबाट": _e("from me", "pronoun"),
    "मसँग": _e("with me", "pronoun"),
    "हामी": _e("we", "pronoun"),
    "हामीलाई": _e("us", "pronoun"),
    "हाम्रो": _e("our", "pronoun"),
    "हाम्रा": _e("our", "pronoun"),
    "हाम्री": _e("our", "pronoun"),
    "हामीले": _e("we", "pronoun"),
    "तिमी": _e("you", "pronoun"),
    "तिमीलाई": _e("you", "pronoun"),
    "तिम्रो": _e("your", "pronoun"),
    "तिम्रा": _e("your", "pronoun"),
    "तिम्री": _e("your", "pronoun"),
    "तिमीले": _e("you", "pronoun"),
    "तँ": _e("you", "pronoun"),
    "तँलाई": _e("you", "pronoun"),
    "तेरो": _e("your", "pronoun"),
    "तपाईं": _e("you", "pronoun"),
    "तपाईंलाई": _e("you", "pronoun"),
    "तपाईंको": _e("your", "pronoun"),
    "तपाईंका": _e("your", "pronoun"),
    "तपाईंकी": _e("your", "pronoun"),
    "ऊ": _e("he", "pronoun"),
    "उसलाई": _e("him", "pronoun"),
    "उसको": _e("his", "pronoun"),
    "उसका": _e("his", "pronoun"),
    "उसकी": _e("her", "pronoun"),
    "उनी": _e("she", "pronoun"),
    "उनलाई": _e("her", "pronoun"),
    "उनको": _e("his", "pronoun"),
    "उनका": _e("his", "pronoun"),
    "उनकी": _e("her", "pronoun"),
    "उहाँ": _e("he", "pronoun"),
    "उहाँलाई": _e("him", "pronoun"),
    "उहाँको": _e("his", "pronoun"),
    "यो": _e("this", "pronoun"),
    "यसलाई": _e("it", "pronoun"),
    "यसको": _e("its", "pronoun"),
    "यी": _e("these", "pronoun"),
    "त्यो": _e("that", "pronoun"),
    "त्यसलाई": _e("it", "pronoun"),
    "त्यसको": _e("its", "pronoun"),
    "ती": _e("those", "pronoun"),
    "यिनी": _e("these", "pronoun"),
    "तिनी": _e("they", "pronoun"),
    "तिनीहरू": _e("they", "pronoun"),
    "आफ्नो": _e("own", "pronoun"),
    "आफ्नै": _e("own", "pronoun"),
    "आफै": _e("myself", "pronoun"),
    "आफैं": _e("myself", "pronoun"),
    "सबै": _e("all", "pronoun"),
    "सबैले": _e("everyone", "pronoun"),
    "केही": _e("some", "pronoun"),
    "कुनै": _e("any", "pronoun"),
    "अरू": _e("other", "pronoun"),
    "अरु": _e("other", "pronoun"),
    "अर्को": _e("another", "pronoun"),
    "हरेक": _e("every", "pronoun"),
    "प्रत्येक": _e("each", "pronoun"),
    "दुवै": _e("both", "pronoun"),
    # Numbers / quantities
    "एक": _e("one"),
    "दुई": _e("two"),
    "तीन": _e("three"),
    "चार": _e("four"),
    "पाँच": _e("five"),
    "सात": _e("seven"),
    "आठ": _e("eight"),
    "नौ": _e("nine"),
    "दस": _e("ten"),
    "बीस": _e("twenty"),
    "तीस": _e("thirty"),
    "चालीस": _e("forty"),
    "पचास": _e("fifty"),
    "सय": _e("hundred"),
    "हजार": _e("thousand"),
    "लाख": _e("hundred thousand"),
    "करोड": _e("crore"),
    # Copulas / auxiliaries (tagged copula for SOV reordering)
    "छ": _e("is", "copula"),
    "छु": _e("am", "copula"),
    "छौ": _e("are", "copula"),
    "छौं": _e("are", "copula"),
    "छन्": _e("are", "copula"),
    "छिन्": _e("are", "copula"),
    "छैन": _e("is not", "copula"),
    "छैनौ": _e("are not", "copula"),
    "छैनन्": _e("are not", "copula"),
    "हो": _e("is", "copula"),
    "हुँ": _e("am", "copula"),
    "हौ": _e("are", "copula"),
    "हौं": _e("are", "copula"),
    "हुन्": _e("are", "copula"),
    "होइन": _e("is not", "copula"),
    "होइनौ": _e("are not", "copula"),
    "होइनन्": _e("are not", "copula"),
    "थिएँ": _e("was", "copula"),
    "थियौ": _e("were", "copula"),
    "थियो": _e("was", "copula"),
    "थिए": _e("were", "copula"),
    "थिइन्": _e("was", "copula"),
    "हुनुहुन्छ": _e("is", "copula"),
    "हुनुहुन्थ्यो": _e("was", "copula"),
    "हुनुहुन्थे": _e("were", "copula"),
    # Question words (tagged question for question-word fronting)
    "के": _e("what", "question"),
    "कति": _e("how much", "question"),
    "कहाँ": _e("where", "question"),
    "कहिले": _e("when", "question"),
    "कसरी": _e("how", "question"),
    "किन": _e("why", "question"),
    "कुन": _e("which", "question"),
    "कस्तो": _e("how", "question"),
    "कस्ले": _e("who", "question"),
    "कसलाई": _e("whom", "question"),
    "कसको": _e("whose", "question"),
    "कहाँबाट": _e("from where", "question"),
    "कहिलेदेखि": _e("since when", "question"),
    # Genitive postpositions (merged onto a preceding noun when possible)
    "को": _e("of", "genitive"),
    "का": _e("of", "genitive"),
    "की": _e("of", "genitive"),
    # Other postpositions / particles
    "मा": _e("in"),
    "बाट": _e("from"),
    "देखि": _e("from"),
    "सम्म": _e("until"),
    "लाई": _e("to"),
    "ले": _e("by"),
    "सँग": _e("with"),
    "सित": _e("with"),
    "बिना": _e("without"),
    "लागि": _e("for"),
    "तर्फ": _e("towards"),
    "बारेमा": _e("about"),
    "अनुसार": _e("according to"),
    "जस्तो": _e("like"),
    "जस्तै": _e("like"),
    "भन्दा": _e("than"),
    "पनि": _e("also", "particle"),
    "मात्र": _e("only", "particle"),
    "मात्रै": _e("only", "particle"),
    "नै": _e("indeed", "particle"),
    "चाहिँ": _e("actually", "particle"),
    "नि": _e("you know", "particle"),
    "त": _e("then", "particle"),
    "है": _e("right", "particle"),
    "कि": _e("or"),
    "तर": _e("but"),
    "र": _e("and"),
    "अनि": _e("and"),
    "वा": _e("or"),
    "यदि": _e("if"),
    "नत्र": _e("otherwise"),
    "किनभने": _e("because"),
    "किनकि": _e("because"),
    "यसैले": _e("therefore"),
    "त्यसैले": _e("therefore"),
    "अझै": _e("still"),
    "अलि": _e("a little"),
    "एकदम": _e("very"),
    "निकै": _e("quite"),
    "सारै": _e("very"),
    "साह्रै": _e("very"),
    "धेरै": _e("very"),
    "थोरै": _e("a little"),
    "अति": _e("very"),
    "पक्का": _e("sure"),
    "शायद": _e("maybe"),
    "सायद": _e("maybe"),
    "होला": _e("maybe"),
    "रैछ": _e("apparently"),
    "सधैं": _e("always"),
    "सधै": _e("always"),
    "फेरि": _e("again"),
    "पहिले": _e("before"),
    "पछि": _e("after"),
    "अगाडि": _e("in front"),
    "पछाडि": _e("behind"),
    "बीच": _e("middle"),
    "बीचमा": _e("in the middle"),
    "माथि": _e("above"),
    "तल": _e("below"),
    "भित्र": _e("inside"),
    "बाहिर": _e("outside"),
    "बायाँ": _e("left"),
    "दायाँ": _e("right"),
    "नजिक": _e("near"),
    "टाढा": _e("far"),
    "यहाँ": _e("here"),
    "त्यहाँ": _e("there"),
    "यता": _e("here"),
    "उता": _e("there"),
    "चाँडै": _e("soon"),
    "ढिलो": _e("late"),
    "अहिले": _e("now", "time"),
    "आज": _e("today", "time"),
    "हिजो": _e("yesterday", "time"),
    "भोलि": _e("tomorrow", "time"),
    "बिहान": _e("morning", "time"),
    "दिउँसो": _e("afternoon", "time"),
    "बेलुका": _e("evening", "time"),
    "साँझ": _e("evening", "time"),
    "रात": _e("night", "time"),
    "आजको": _e("today's"),
    "भोलिको": _e("tomorrow's"),
    "हिजोको": _e("yesterday's"),
    "पहिलो": _e("first"),
    "दोस्रो": _e("second"),
    "तेस्रो": _e("third"),
    "अन्तिम": _e("final"),
    "लास्टमा": _e("lastly"),
    "सुरु": _e("start"),
    "अन्त्य": _e("end"),
    "बजे": _e("o'clock", "time"),
    # Common finite verbs (tagged verb for SOV reordering)
    "गर्छु": _e("do", "verb"),
    "गर्छौ": _e("do", "verb"),
    "गर्छ": _e("does", "verb"),
    "गर्छन्": _e("do", "verb"),
    "गर्दिन": _e("do not", "verb"),
    "गर्दिनँ": _e("do not", "verb"),
    "गर्दैन": _e("does not", "verb"),
    "गर्दैनन्": _e("do not", "verb"),
    "गरेँ": _e("did", "verb"),
    "गर्यौ": _e("did", "verb"),
    "गर्यो": _e("did", "verb"),
    "गरे": _e("did", "verb"),
    "गरिन्": _e("did", "verb"),
    "गर": _e("do", "verb"),
    "गर्नु": _e("do", "verb"),
    "गर्नुहोस्": _e("please do", "verb"),
    "गर्न": _e("to do", "verb"),
    "गर्ने": _e("doing", "verb"),
    "गरेको": _e("done", "verb"),
    "गरेकी": _e("done", "verb"),
    "गरेका": _e("done", "verb"),
    "गर्दै": _e("doing", "verb"),
    "गर्दा": _e("while doing", "verb"),
    "गरेर": _e("after doing", "verb"),
    "गरिरहेको": _e("doing", "verb"),
    "भयो": _e("happened", "verb"),
    "भएन": _e("did not happen", "verb"),
    "भएँ": _e("happened", "verb"),
    "भयौ": _e("happened", "verb"),
    "भए": _e("happened", "verb"),
    "भइन्": _e("happened", "verb"),
    "भएको": _e("happened", "verb"),
    "भएकी": _e("happened", "verb"),
    "भएका": _e("happened", "verb"),
    "हुन्छ": _e("happens", "verb"),
    "हुन्छु": _e("happen", "verb"),
    "हुन्छौ": _e("happen", "verb"),
    "हुन्छन्": _e("happen", "verb"),
    "हुँदैन": _e("does not happen", "verb"),
    "हुनेछ": _e("will happen", "verb"),
    "हुने": _e("happening", "verb"),
    "हुन": _e("to happen", "verb"),
    "हुनु": _e("be", "verb"),
    "हुनुहोस्": _e("please be", "verb"),
    "हुन्थ्यो": _e("used to happen", "verb"),
    "आयो": _e("came", "verb"),
    "आएँ": _e("came", "verb"),
    "आयौ": _e("came", "verb"),
    "आए": _e("came", "verb"),
    "आइन्": _e("came", "verb"),
    "आएको": _e("came", "verb"),
    "आएकी": _e("came", "verb"),
    "आएका": _e("came", "verb"),
    "आउँछु": _e("come", "verb"),
    "आउँछौ": _e("come", "verb"),
    "आउँछ": _e("comes", "verb"),
    "आउँछन्": _e("come", "verb"),
    "आउने": _e("coming", "verb"),
    "आउनु": _e("come", "verb"),
    "आउनुहोस्": _e("please come", "verb"),
    "आउन": _e("to come", "verb"),
    "आइरहेको": _e("coming", "verb"),
    "गयो": _e("went", "verb"),
    "गइसक्यो": _e("went", "verb"),
    "गएँ": _e("went", "verb"),
    "गयौ": _e("went", "verb"),
    "गए": _e("went", "verb"),
    "गइन्": _e("went", "verb"),
    "गएको": _e("went", "verb"),
    "गएकी": _e("went", "verb"),
    "गएका": _e("went", "verb"),
    "जान्छु": _e("go", "verb"),
    "जान्छौ": _e("go", "verb"),
    "जान्छ": _e("goes", "verb"),
    "जान्छन्": _e("go", "verb"),
    "जाने": _e("going", "verb"),
    "जानु": _e("go", "verb"),
    "जानुहोस्": _e("please go", "verb"),
    "जान": _e("to go", "verb"),
    "जा": _e("go", "verb"),
    "जाऊ": _e("go", "verb"),
    "जाऔं": _e("let's go", "verb"),
    "जाँदा": _e("while going", "verb"),
    "जाँदै": _e("going", "verb"),
    "गइरहेको": _e("going", "verb"),
    "खायो": _e("ate", "verb"),
    "खाए": _e("ate", "verb"),
    "खाएको": _e("ate", "verb"),
    "खान्छु": _e("eat", "verb"),
    "खान्छ": _e("eats", "verb"),
    "खाने": _e("eating", "verb"),
    "खान": _e("to eat", "verb"),
    "खानु": _e("eat", "verb"),
    "खानुहोस्": _e("please eat", "verb"),
    "पियो": _e("drank", "verb"),
    "पिए": _e("drank", "verb"),
    "पिउँछ": _e("drinks", "verb"),
    "पिउँछु": _e("drink", "verb"),
    "पिउने": _e("drinking", "verb"),
    "पिउन": _e("to drink", "verb"),
    "पढ्यो": _e("read", "verb"),
    "पढे": _e("read", "verb"),
    "पढ्छ": _e("reads", "verb"),
    "पढ्छु": _e("read", "verb"),
    "पढ्ने": _e("reading", "verb"),
    "पढ्न": _e("to read", "verb"),
    "लेख्यो": _e("wrote", "verb"),
    "लेखे": _e("wrote", "verb"),
    "लेख्छ": _e("writes", "verb"),
    "लेख्छु": _e("write", "verb"),
    "लेख्ने": _e("writing", "verb"),
    "लेख्न": _e("to write", "verb"),
    "सुन्यो": _e("heard", "verb"),
    "सुने": _e("heard", "verb"),
    "सुन्छ": _e("listens", "verb"),
    "सुन्छु": _e("listen", "verb"),
    "सुन्ने": _e("listening", "verb"),
    "सुन्न": _e("to listen", "verb"),
    "सुन्नुहोस्": _e("please listen", "verb"),
    "हेर्यो": _e("saw", "verb"),
    "हेरे": _e("saw", "verb"),
    "हेरेको": _e("watched", "verb"),
    "हेर्छ": _e("watches", "verb"),
    "हेर्छु": _e("watch", "verb"),
    "हेर्ने": _e("watching", "verb"),
    "हेर्न": _e("to see", "verb"),
    "हेर्नुहोस्": _e("please see", "verb"),
    "हेर्दा": _e("while seeing", "verb"),
    "भन्यो": _e("said", "verb"),
    "भने": _e("said", "verb"),
    "भन्छ": _e("says", "verb"),
    "भन्छु": _e("say", "verb"),
    "भन्ने": _e("saying", "verb"),
    "भन्न": _e("to say", "verb"),
    "भन्नु": _e("say", "verb"),
    "भन्नुहोस्": _e("please say", "verb"),
    "भनेर": _e("saying", "verb"),
    "सोध्यो": _e("asked", "verb"),
    "सोधे": _e("asked", "verb"),
    "सोध्छ": _e("asks", "verb"),
    "सोध्ने": _e("asking", "verb"),
    "सोध्न": _e("to ask", "verb"),
    "सोध्नुहोस्": _e("please ask", "verb"),
    "बुझ्यो": _e("understood", "verb"),
    "बुझे": _e("understood", "verb"),
    "बुझ्छ": _e("understands", "verb"),
    "बुझ्ने": _e("understanding", "verb"),
    "बुझ्न": _e("to understand", "verb"),
    "दियो": _e("gave", "verb"),
    "दिए": _e("gave", "verb"),
    "दिएको": _e("gave", "verb"),
    "दिन्छ": _e("gives", "verb"),
    "दिन्छु": _e("give", "verb"),
    "दिने": _e("giving", "verb"),
    "दिनु": _e("give", "verb"),
    "दिनुहोस्": _e("please give", "verb"),
    "लियो": _e("took", "verb"),
    "लिए": _e("took", "verb"),
    "लिन्छ": _e("takes", "verb"),
    "लिन्छु": _e("take", "verb"),
    "लिने": _e("taking", "verb"),
    "लिन": _e("to take", "verb"),
    "लिनु": _e("take", "verb"),
    "लिनुहोस्": _e("please take", "verb"),
    "पायो": _e("got", "verb"),
    "पाय": _e("got", "verb"),
    "पाए": _e("got", "verb"),
    "पाउँछ": _e("gets", "verb"),
    "पाउँछु": _e("get", "verb"),
    "पाउने": _e("getting", "verb"),
    "पाउन": _e("to get", "verb"),
    "पाऊँ": _e("get", "verb"),
    "पठायो": _e("sent", "verb"),
    "पठाए": _e("sent", "verb"),
    "पठाएको": _e("sent", "verb"),
    "पठाउँछ": _e("sends", "verb"),
    "पठाउँछु": _e("send", "verb"),
    "पठाउने": _e("sending", "verb"),
    "पठाउन": _e("to send", "verb"),
    "पठाउनु": _e("send", "verb"),
    "पठाउनुहोस्": _e("please send", "verb"),
    "खोज्यो": _e("searched", "verb"),
    "खोजे": _e("searched", "verb"),
    "खोज्छ": _e("searches", "verb"),
    "खोज्ने": _e("searching", "verb"),
    "खोज्न": _e("to search", "verb"),
    "बस्यो": _e("sat", "verb"),
    "बसे": _e("sat", "verb"),
    "बस्छ": _e("sits", "verb"),
    "बस्ने": _e("sitting", "verb"),
    "बस्न": _e("to sit", "verb"),
    "उठ्यो": _e("woke up", "verb"),
    "उठे": _e("woke up", "verb"),
    "उठ्छ": _e("wakes up", "verb"),
    "उठ्ने": _e("waking up", "verb"),
    "उठ्न": _e("to wake up", "verb"),
    "सुत्यो": _e("slept", "verb"),
    "सुते": _e("slept", "verb"),
    "सुत्छ": _e("sleeps", "verb"),
    "सुत्ने": _e("sleeping", "verb"),
    "सुत्न": _e("to sleep", "verb"),
    "चाहियो": _e("needed", "verb"),
    "चाहिन्छ": _e("is needed", "verb"),
    "चाहन्छु": _e("want", "verb"),
    "चाहन्छ": _e("wants", "verb"),
    "चाहने": _e("wanting", "verb"),
    "चाहे": _e("wanted", "verb"),
    "सकिन्छ": _e("can", "verb"),
    "सकिँदैन": _e("cannot", "verb"),
    "सक्छु": _e("can", "verb"),
    "सक्छ": _e("can", "verb"),
    "सक्ने": _e("can", "verb"),
    "पर्छ": _e("needed", "verb"),
    "लाग्छ": _e("seems", "verb"),
    "लाग्यो": _e("felt", "verb"),
    "लागेको": _e("felt", "verb"),
    "बनायो": _e("made", "verb"),
    "बनाए": _e("made", "verb"),
    "बनाउँछ": _e("makes", "verb"),
    "बनाउने": _e("making", "verb"),
    "बनाउन": _e("to make", "verb"),
    "लागिराछ": _e("is attached", "verb"),
    # Nouns / common vocabulary
    "नाम": _e("name", "noun"),
    "घर": _e("home", "noun"),
    "कोठा": _e("room", "noun"),
    "ढोका": _e("door", "noun"),
    "झ्याल": _e("window", "noun"),
    "अफिस": _e("office", "noun"),
    "स्कुल": _e("school", "noun"),
    "कलेज": _e("college", "noun"),
    "विद्यालय": _e("school", "noun"),
    "बजार": _e("market", "noun"),
    "पसल": _e("shop", "noun"),
    "बोतल": _e("bottle", "noun"),
    "गिलास": _e("glass", "noun"),
    "कप": _e("cup", "noun"),
    "मग": _e("mug", "noun"),
    "जग": _e("jug", "noun"),
    "बाल्टिन": _e("bucket", "noun"),
    "बट्टा": _e("jar", "noun"),
    "ट्याङ्की": _e("tank", "noun"),
    "भाँडो": _e("pot", "noun"),
    "प्याकेट": _e("packet", "noun"),
    "पैसा": _e("money", "noun"),
    "रुपैयाँ": _e("rupees", "noun"),
    "रुपैया": _e("rupees", "noun"),
    "रकम": _e("amount", "noun"),
    "खाता": _e("account", "noun"),
    "ब्यालेन्स": _e("balance", "noun"),
    "बैंक": _e("bank", "noun"),
    "फोन": _e("phone", "noun"),
    "नम्बर": _e("number", "noun"),
    "इमेल": _e("email", "noun"),
    "सन्देश": _e("message", "noun"),
    "म्यासेज": _e("message", "noun"),
    "कुरा": _e("matter", "noun"),
    "कथा": _e("story", "noun"),
    "गीत": _e("song", "noun"),
    "गित": _e("song", "noun"),
    "संगीत": _e("music", "noun"),
    "फिल्म": _e("movie", "noun"),
    "मुभी": _e("movie", "noun"),
    "भिडियो": _e("video", "noun"),
    "खेल": _e("game", "noun"),
    "समय": _e("time", "noun"),
    "दिन": _e("day", "noun"),
    "हप्ता": _e("week", "time"),
    "महिना": _e("month", "time"),
    "वर्ष": _e("year", "time"),
    "घण्टा": _e("hour", "time"),
    "मिनेट": _e("minutes", "time"),
    "सेकेन्ड": _e("seconds", "noun"),
    "मान्छे": _e("person", "noun"),
    "मानिस": _e("person", "noun"),
    "केटा": _e("boy", "noun"),
    "केटी": _e("girl", "noun"),
    "दाइ": _e("brother", "noun"),
    "दिदी": _e("sister", "noun"),
    "भाइ": _e("brother", "noun"),
    "बहिनी": _e("sister", "noun"),
    "बैनी": _e("sister", "noun"),
    "बुबा": _e("father", "noun"),
    "बा": _e("father", "noun"),
    "आमा": _e("mother", "noun"),
    "साथी": _e("friend", "noun"),
    "सर": _e("sir", "noun"),
    "म्याम": _e("madam", "noun"),
    "परिवार": _e("family", "noun"),
    "उमेर": _e("age", "noun"),
    "ठेगाना": _e("address", "noun"),
    "देश": _e("country", "noun"),
    "नेपाल": _e("Nepal", "noun"),
    "नेपाली": _e("Nepali", "noun"),
    "भाषा": _e("language", "noun"),
    "अंग्रेजी": _e("English", "noun"),
    "अंग्रेज़ी": _e("English", "noun"),
    "खाना": _e("food", "noun"),
    "पानी": _e("water", "noun"),
    "चिया": _e("tea", "noun"),
    "दूध": _e("milk", "noun"),
    "भात": _e("rice", "noun"),
    "तरकारी": _e("vegetables", "noun"),
    "फलफूल": _e("fruit", "noun"),
    "रोटी": _e("bread", "noun"),
    "आलु": _e("potato", "noun"),
    "मासु": _e("meat", "noun"),
    "माछा": _e("fish", "noun"),
    "अण्डा": _e("egg", "noun"),
    "नुन": _e("salt", "noun"),
    "चिनी": _e("sugar", "noun"),
    "तेल": _e("oil", "noun"),
    "बाटो": _e("road", "noun"),
    "गाडी": _e("car", "noun"),
    "बस": _e("bus", "noun"),
    "ट्राफिक": _e("traffic", "noun"),
    "अस्पताल": _e("hospital", "noun"),
    "डाक्टर": _e("doctor", "noun"),
    "औषधि": _e("medicine", "noun"),
    "स्वास्थ्य": _e("health", "noun"),
    "काम": _e("work", "noun"),
    "जागिर": _e("job", "noun"),
    "पढाइ": _e("study", "noun"),
    "विद्यार्थी": _e("student", "noun"),
    "शिक्षक": _e("teacher", "noun"),
    "बिदा": _e("holiday", "noun"),
    "गाउँ": _e("village", "noun"),
    "शहर": _e("city", "noun"),
    "काठमाडौं": _e("Kathmandu", "noun"),
    "पोखरा": _e("Pokhara", "noun"),
    "ठाउँ": _e("place", "noun"),
    "राम": _e("Ram", "noun"),
    "सीता": _e("Sita", "noun"),
    "तिहार": _e("Tihar", "noun"),
    "दशैं": _e("Dashain", "noun"),
    "जन्मदिन": _e("birthday", "noun"),
    "इतिहास": _e("history", "noun"),
    "संस्कृति": _e("culture", "noun"),
    "परम्परा": _e("tradition", "noun"),
    "सेवा": _e("service", "noun"),
    "जानकारी": _e("information", "noun"),
    "प्रश्न": _e("question", "noun"),
    "उत्तर": _e("answer", "noun"),
    "सल्लाह": _e("advice", "noun"),
    "मद्दत": _e("help", "noun"),
    "सहयोग": _e("support", "noun"),
    "खतरा": _e("danger", "noun"),
    "पत्रकार": _e("journalist", "noun"),
    "सम्राट": _e("emperor", "noun"),
    "घोडा": _e("horse", "noun"),
    "टीका": _e("tika", "noun"),
    "आशा": _e("hope", "noun"),
    "सपना": _e("dream", "noun"),
    "माया": _e("love", "noun"),
    "मन": _e("mind", "noun"),
    "आवाज": _e("voice", "noun"),
    "भविष्य": _e("future", "noun"),
    "वर्तमान": _e("present", "noun"),
    "अतीत": _e("past", "noun"),
    "सफलता": _e("success", "noun"),
    "असफलता": _e("failure", "noun"),
    "अवसर": _e("opportunity", "noun"),
    "चुनौती": _e("challenge", "noun"),
    "परिवर्तन": _e("change", "noun"),
    "विकास": _e("development", "noun"),
    "शान्ति": _e("peace", "noun"),
    "स्वतन्त्रता": _e("freedom", "noun"),
    "निर्णय": _e("decision", "noun"),
    "प्रयास": _e("effort", "noun"),
    "विश्वास": _e("trust", "noun"),
    # Adjectives / adverbs / greetings / misc
    "राम्रो": _e("good"),
    "नराम्रो": _e("bad"),
    "ठीक": _e("okay"),
    "ठिक": _e("okay"),
    "ठीकै": _e("okay"),
    "ठिकै": _e("okay"),
    "राम्ररी": _e("well"),
    "सानो": _e("small"),
    "ठूलो": _e("big"),
    "लामो": _e("long"),
    "छोटो": _e("short"),
    "नयाँ": _e("new"),
    "पुरानो": _e("old"),
    "सजिलो": _e("easy"),
    "गाह्रो": _e("difficult"),
    "छिटो": _e("fast"),
    "खुसी": _e("happy"),
    "दुःखी": _e("sad"),
    "रिस": _e("anger"),
    "डर": _e("fear"),
    "सत्य": _e("truth"),
    "झूट": _e("lie"),
    "सही": _e("correct"),
    "गलत": _e("wrong"),
    "जरुरी": _e("necessary"),
    "महत्त्वपूर्ण": _e("important"),
    "सम्भव": _e("possible"),
    "असम्भव": _e("impossible"),
    "पूरा": _e("complete"),
    "खाली": _e("empty"),
    "रमाइलो": _e("fun"),
    "मजा": _e("fun"),
    "मिठो": _e("delicious"),
    "धन्यवाद": _e("thank you"),
    "कृपया": _e("please"),
    "नमस्ते": _e("hello"),
    "नमस्कार": _e("hello"),
    "बधाई": _e("congratulations"),
    "हार्दिक": _e("heartfelt"),
    "शुभ": _e("good"),
    "रात्री": _e("night"),
    "प्रभात": _e("morning"),
    "सुप्रभात": _e("good morning"),
    "स्वागत": _e("welcome"),
    "माफ": _e("sorry"),
    "गल्ती": _e("mistake"),
    "शुभकामना": _e("best wishes"),
    "आशीर्वाद": _e("blessing"),
    "प्रार्थना": _e("prayer"),
    "मन्दिर": _e("temple"),
    "जय": _e("victory"),
    "कमेडी": _e("comedy"),
    "लगभग": _e("almost"),
    "धेरैजसो": _e("mostly"),
    "अभारि": _e("burden"),
    "तफिलिम": _e("entertainment"),
    "विचरा": _e("poor thing"),
    "प्रति": _e("per"),
    "साथ": _e("with"),
    "मार्फत": _e("through"),
    "अन्तर्गत": _e("under"),
    "द्वारा": _e("by"),
    "कारण": _e("reason"),
    "कृपा": _e("kindness"),
}

# ---------------------------------------------------------------------------
# Multi-word phrases (matched longest-first across adjacent clause tokens).
# ---------------------------------------------------------------------------
PHRASE_TABLE: dict[str, tuple[str, str]] = {
    "मेरो नाम": ("my name", "other"),
    "तपाईंको नाम": ("your name", "other"),
    "उनको नाम": ("his name", "other"),
    "उहाँको नाम": ("his name", "other"),
    "हाम्रो नाम": ("our name", "other"),
    "मेरो घर": ("my home", "other"),
    "मेरो खाता": ("my account", "other"),
    "मेरो खाताको ब्यालेन्स": ("my account balance", "other"),
    "खाताको ब्यालेन्स": ("account balance", "other"),
    "भाइ के भने चाहिँ": ("what did brother say", "other"),
    "के भने चाहिँ": ("what was said", "other"),
    "कति बजे": ("what time", "question"),
    "कति रुपैयाँ": ("how many rupees", "question"),
    "कति पैसा": ("how much money", "question"),
    "ठीक छ": ("is okay", "copula_phrase"),
    "ठीकै छ": ("is okay", "copula_phrase"),
    "ठिक छ": ("is okay", "copula_phrase"),
    "ठिकै छ": ("is okay", "copula_phrase"),
    "ठीक हुन्छ": ("is okay", "copula_phrase"),
    "को हो": ("who is", "question_copula"),
    "को छ": ("who is", "question_copula"),
    "को हुन्": ("who is", "question_copula"),
    "मलाई थाहा छ": ("I know", "other"),
    "मलाई थाहा छैन": ("I do not know", "other"),
    "मलाई मन पर्छ": ("I like", "other"),
    "मलाई लाग्छ": ("I think", "other"),
    "थाहा छ": ("know", "verb"),
    "थाहा छैन": ("do not know", "verb"),
    "मन पर्छ": ("like", "verb"),
    "फेरि भेटौंला": ("see you again", "other"),
    "भेटौंला": ("see you", "other"),
    "धेरै धेरै धन्यवाद": ("thank you very much", "other"),
    "हार्दिक बधाई": ("congratulations", "other"),
    "शुभ रात्री": ("good night", "other"),
    "शुभ प्रभात": ("good morning", "other"),
    "नयाँ वर्ष": ("New Year", "other"),
    "जन्मदिनको शुभकामना": ("happy birthday", "other"),
    "माफ गर्नुहोस्": ("sorry", "other"),
    "घरमा": ("at home", "other"),
    "घरबाट": ("from home", "other"),
    "अफिसमा": ("at office", "other"),
    "स्कुलमा": ("at school", "other"),
    "बजारमा": ("in market", "other"),
    "काठमाडौंमा": ("in Kathmandu", "other"),
}

PHRASES: tuple[_Phrase, ...] = tuple(
    _Phrase(tokens=tuple(key.split()), en=value[0], pos=value[1])
    for key, value in sorted(
        PHRASE_TABLE.items(), key=lambda item: (-len(item[0].split()), item[0])
    )
)

# Explicit postposition suffix rules: suffix -> template using the stem entry.
SUFFIX_RULES: tuple[tuple[str, str], ...] = (
    ("लाई", "to {stem}"),
    ("बाट", "from {stem}"),
    ("सँग", "with {stem}"),
    ("सित", "with {stem}"),
    ("को", "{stem}'s"),
    ("का", "{stem}'s"),
    ("की", "{stem}'s"),
    ("मा", "in {stem}"),
)

_SUFFIXABLE_POS = frozenset({"noun"})
_SAFE_GENITIVE_POS = frozenset({"noun", "english"})
_NO_GENITIVE_MERGE_POS = frozenset(
    {
        "pronoun",
        "question",
        "copula",
        "copula_phrase",
        "verb",
        "genitive",
        "particle",
        "unmapped",
        "literal",
        "question_copula",
    }
)
_SUBSTANCE_NOUNS = frozenset(
    {
        "water",
        "milk",
        "tea",
        "coffee",
        "juice",
        "oil",
        "rice",
        "food",
        "sugar",
        "salt",
        "honey",
        "soup",
        "wine",
        "beer",
        "petrol",
        "fuel",
        "diesel",
        "blood",
        "air",
        "sand",
        "soil",
        "cement",
        "wood",
        "iron",
        "steel",
        "gold",
        "silver",
        "plastic",
        "paper",
        "cloth",
        "medicine",
        "rain",
        "curd",
        "yogurt",
        "butter",
        "ghee",
        "flour",
        "lentils",
        "vegetables",
        "fruit",
        "meat",
        "fish",
        "egg",
        "eggs",
        "bread",
        "potato",
        "potatoes",
        "पानी",
        "दूध",
        "चिया",
        "तेल",
        "भात",
        "खाना",
        "चिनी",
        "नुन",
        "मासु",
        "माछा",
        "अण्डा",
        "रोटी",
        "फलफूल",
        "तरकारी",
        "आलु",
    }
)
_CLEAN_PUNCT_BEFORE_RE = re.compile(r"[ \t]+([,.!?;:])")
_CLEAN_SPACES_RE = re.compile(r"[ \t]{2,}")
_CURRENCY_SYMBOLS = {"₹": "rupees", "$": "dollars", "€": "euros", "£": "pounds"}
_ASCII_DIGITS = str.maketrans("०१२३४५६७८९", "0123456789")
_CURRENCY_WORDS = frozenset({"rupees", "dollars", "euros", "pounds"})


def _is_probable_english(token: str) -> bool:
    """Return True for an English-guard word or a simple English inflection.

    The v4 guard wordlist is exact-token; this safe morphological check keeps
    common English plurals/verb forms (``notes``, ``meetings``, ``played``,
    ``making``) counted as preserved English rather than flagged as unmapped,
    while unresolved Romanized Nepali tokens (``pani``, ``ma``) still flag.
    """
    if _is_english_word(token):
        return True
    word = token.lower().replace("’", "'")
    if not (word.isascii() and word.isalpha()) or len(word) < 4:
        return False
    if word.endswith("ies") and _is_english_word(word[:-3] + "y"):
        return True
    if word.endswith("es") and _is_english_word(word[:-2]):
        return True
    if word.endswith("s") and _is_english_word(word[:-1]):
        return True
    if word.endswith("ing") and (
        _is_english_word(word[:-3]) or _is_english_word(word[:-3] + "e")
    ):
        return True
    if word.endswith("ed") and (
        _is_english_word(word[:-2])
        or _is_english_word(word[:-1])
        or _is_english_word(word[:-3] + "y")
    ):
        return True
    if word.endswith("ly") and _is_english_word(word[:-2]):
        return True
    if word.endswith("er") and _is_english_word(word[:-2]):
        return True
    if word.endswith("est") and _is_english_word(word[:-3]):
        return True
    return False


def _match_phrase(tokens: list[Token], index: int) -> tuple[_Phrase, int] | None:
    """Return the longest phrase matching clause tokens at ``index``."""
    for phrase in PHRASES:
        size = len(phrase.tokens)
        if index + size > len(tokens):
            continue
        if all(
            tokens[index + offset].text == expected
            for offset, expected in enumerate(phrase.tokens)
        ):
            return phrase, size
    return None


def _lookup_word(word: str) -> _Entry | None:
    """Look up a Devanagari word, falling back to explicit suffix rules."""
    exact = LEXICON.get(word)
    if exact is not None:
        return exact
    for suffix, template in SUFFIX_RULES:
        if not word.endswith(suffix) or len(word) <= len(suffix):
            continue
        stem = word[: -len(suffix)]
        stem_entry = LEXICON.get(stem)
        if stem_entry is None or stem_entry.pos not in _SUFFIXABLE_POS:
            continue
        translated = template.format(stem=stem_entry.en)
        return _Entry(translated, "word")
    return None


def _resolve_genitives(chunks: list[_Chunk]) -> list[_Chunk]:
    """Resolve a genitive particle (को/का/की) only for safe adjacent noun pairs.

    Applies only when the chunk immediately before the particle and the chunk
    immediately after it are both known nouns/English nouns (adjacent pair). It
    never merges/reorders across verbs, clauses, or unknown words:

    * Substance/material/inanimate ``X`` + ``को`` + container/object ``Y``
      → ``Y of X`` as one noun chunk (``पानी को bottle`` → ``bottle of water``).
    * Other safe noun pairs → possessive ``X's Y`` (``account को balance`` →
      ``account's balance``).
    * Anything else keeps a literal ``of`` preposition chunk (so the verb
      reorder rules do not move verbs across it).
    """
    resolved: list[_Chunk] = []
    index = 0
    while index < len(chunks):
        chunk = chunks[index]
        if chunk.pos != "genitive":
            resolved.append(chunk)
            index += 1
            continue
        owner = resolved[-1] if resolved else None
        target = chunks[index + 1] if index + 1 < len(chunks) else None
        if (
            owner is not None
            and target is not None
            and owner.pos in _SAFE_GENITIVE_POS
            and target.pos in _SAFE_GENITIVE_POS
            and owner.text
            and target.text
        ):
            owner_lower = owner.text.lower()
            target_lower = target.text.lower()
            if owner_lower in _SUBSTANCE_NOUNS and target_lower in WATER_CONTAINER_NOUNS:
                resolved.pop()
                resolved.append(_Chunk(f"{target.text} of {owner.text}", "noun"))
                index += 2
                continue
            possessive = (
                f"{owner.text}'" if owner.text.endswith("s") else f"{owner.text}'s"
            )
            resolved[-1] = _Chunk(possessive, "noun")
            index += 1
            continue
        resolved.append(_Chunk("of", "preposition"))
        index += 1
    return resolved


def _merge_time(chunks: list[_Chunk]) -> list[_Chunk]:
    """Merge numeric time patterns into concise English-style time chunks."""
    merged: list[_Chunk] = []
    index = 0
    while index < len(chunks):
        # Digit ":" Digit ["o'clock"]
        if (
            index + 2 < len(chunks)
            and chunks[index].pos == "number"
            and chunks[index].text.isdigit()
            and chunks[index + 1].text == ":"
            and chunks[index + 2].pos == "number"
            and chunks[index + 2].text.isdigit()
        ):
            time_text = f"{chunks[index].text}:{chunks[index + 2].text}"
            next_index = index + 3
            if (
                next_index < len(chunks)
                and chunks[next_index].pos == "time"
                and chunks[next_index].text == "o'clock"
            ):
                next_index += 1
            merged.append(_Chunk(time_text, "time"))
            index = next_index
            continue
        # Digit "o'clock" Digit "minutes" -> H:MM
        if (
            index + 3 < len(chunks)
            and chunks[index].pos == "number"
            and chunks[index].text.isdigit()
            and chunks[index + 1].pos == "time"
            and chunks[index + 1].text == "o'clock"
            and chunks[index + 2].pos == "number"
            and chunks[index + 2].text.isdigit()
            and chunks[index + 3].pos == "time"
            and chunks[index + 3].text == "minutes"
        ):
            minutes = chunks[index + 2].text.zfill(2)
            merged.append(_Chunk(f"{chunks[index].text}:{minutes}", "time"))
            index += 4
            continue
        # Digit "o'clock" -> H:00
        if (
            index + 1 < len(chunks)
            and chunks[index].pos == "number"
            and chunks[index].text.isdigit()
            and chunks[index + 1].pos == "time"
            and chunks[index + 1].text == "o'clock"
        ):
            merged.append(_Chunk(f"{chunks[index].text}:00", "time"))
            index += 2
            continue
        # Digit "minutes" -> "N minutes"
        if (
            index + 1 < len(chunks)
            and chunks[index].pos == "number"
            and chunks[index].text.isdigit()
            and chunks[index + 1].pos == "time"
            and chunks[index + 1].text == "minutes"
        ):
            merged.append(_Chunk(f"{chunks[index].text} minutes", "time"))
            index += 2
            continue
        merged.append(chunks[index])
        index += 1
    return merged


def _reorder(chunks: list[_Chunk]) -> list[_Chunk]:
    """Apply deterministic Nepali SOV -> English SVO style reordering rules."""
    if not chunks:
        return chunks
    last = chunks[-1]

    if len(chunks) == 1 and last.pos == "question_copula":
        return [last, _Chunk("it", "pronoun")]

    if len(chunks) >= 2 and last.pos == "question_copula":
        return [last, *chunks[:-1]]

    if len(chunks) >= 2 and last.pos == "copula":
        previous = chunks[-2]
        if previous.pos == "preposition":
            return chunks
        if previous.pos == "question":
            question = previous
            subject = chunks[:-2]
            if subject:
                return [question, last, *subject]
            return [question, last, _Chunk("it", "pronoun")]
        if len(chunks) == 2:
            if previous.pos == "pronoun":
                return chunks
            return [_Chunk("it", "pronoun"), last, previous]
        prefix = chunks[:-2]
        predicate = previous
        if (
            len(chunks) >= 3
            and predicate.pos == "number"
            and (
                chunks[-3].pos == "currency"
                or chunks[-3].text in _CURRENCY_WORDS
            )
        ):
            currency = chunks[-3]
            head = chunks[:-3]
            if head:
                return [*head, last, currency, predicate]
            return [_Chunk("it", "pronoun"), last, currency, predicate]
        if (
            prefix
            and predicate.pos in {"noun", "english"}
            and all(chunk.pos in {"time", "number"} for chunk in prefix)
        ):
            return [predicate, last, *prefix]
        return [*prefix, last, predicate]

    if len(chunks) >= 2 and last.pos == "verb":
        if chunks[-2].pos == "preposition":
            return chunks
        if len(chunks) >= 3:
            prefix = chunks[:-2]
            predicate = chunks[-2]
            return [*prefix, last, predicate]
        first = chunks[0]
        if first.pos == "pronoun":
            return chunks
        return [last, first]

    return chunks


def _translate_clause(
    tokens: list[Token], unmapped: list[str], counters: _Counters
) -> str:
    """Translate one punctuation-free clause of tokens."""
    chunks: list[_Chunk] = []
    index = 0
    while index < len(tokens):
        token = tokens[index]
        if token.script == "devanagari":
            match = _match_phrase(tokens, index)
            if match is not None:
                phrase, size = match
                chunks.append(_Chunk(phrase.en, phrase.pos))
                counters.translated += size
                index += size
                continue
            entry = _lookup_word(token.text)
            if entry is None:
                unmapped.append(token.text)
                counters.unmapped += 1
                chunks.append(_Chunk(token.text, "unmapped"))
            else:
                chunks.append(_Chunk(entry.en, entry.pos))
                counters.translated += 1
            index += 1
        elif token.script == "latin":
            if water_context_reason(tokens, index) is not None:
                counters.translated += 1
                chunks.append(_Chunk("water", "noun"))
            elif _is_probable_english(token.text):
                counters.english += 1
                chunks.append(_Chunk(token.text, "english"))
            else:
                unmapped.append(token.text)
                counters.unmapped += 1
                chunks.append(_Chunk(token.text, "unmapped"))
            index += 1
        elif token.script == "digit":
            chunks.append(_Chunk(token.text.translate(_ASCII_DIGITS), "number"))
            index += 1
        elif token.text in _CURRENCY_SYMBOLS:
            chunks.append(_Chunk(_CURRENCY_SYMBOLS[token.text], "currency"))
            index += 1
        else:
            chunks.append(_Chunk(token.text, "literal"))
            index += 1

    chunks = _merge_time(chunks)
    chunks = _resolve_genitives(chunks)
    chunks = _reorder(chunks)
    if len(chunks) == 1 and chunks[0].pos == "copula_phrase":
        return f"it {chunks[0].text}"
    return " ".join(chunk.text for chunk in chunks if chunk.text)


def _is_boundary(tokens: list[Token], index: int) -> bool:
    """Return True when token at ``index`` ends the current clause."""
    token = tokens[index]
    if token.script == "punct":
        if token.text == ":" and index > 0 and index + 1 < len(tokens):
            previous = tokens[index - 1]
            following = tokens[index + 1]
            if (
                previous.script == "digit"
                and following.script == "digit"
                and previous.end == token.start
                and token.end == following.start
            ):
                return False
        return True
    return token.script == "other" and token.text not in _CURRENCY_SYMBOLS


def _boundary_text(token: Token) -> str:
    """Return boundary punctuation/other token text for English output."""
    if token.script == "punct" and token.text == "।":
        return "."
    return token.text


def _clean_output(raw: str) -> str:
    """Normalize spacing around punctuation and collapse extra spaces."""
    cleaned = raw.replace("।", ".")
    cleaned = _CLEAN_PUNCT_BEFORE_RE.sub(r"\1", cleaned)
    cleaned = _CLEAN_SPACES_RE.sub(" ", cleaned)
    return cleaned.strip()


def to_english(text: str) -> EnglishTranslation:
    """Deterministically map normalized Nepali + English text to English.

    The function tokenizes ``text`` using the project tokenizer, translates
    Devanagari tokens/phrases with the curated lexicon + phrase table + suffix
    rules, preserves English/Latin and punctuation, applies deterministic
    clause reordering, and keeps unknown tokens verbatim while reporting them
    in ``EnglishTranslation.unmapped``. It never guesses an unknown mapping.

    Args:
        text: Usually the output of ``normalize`` (Devanagari + preserved
            English) or ``pre_tts_normalize`` / ``post_asr_normalize``.

    Returns:
        An :class:`EnglishTranslation`.
    """
    if not text:
        return EnglishTranslation(
            text="", unmapped=(), unmapped_count=0, translated_words=0, english_words=0
        )
    tokens = tokenize(text)
    if not tokens:
        return EnglishTranslation(
            text="", unmapped=(), unmapped_count=0, translated_words=0, english_words=0
        )

    counters = _Counters()
    unmapped_list: list[str] = []
    pieces: list[str] = []
    cursor = 0
    index = 0
    while index < len(tokens):
        token = tokens[index]
        if _is_boundary(tokens, index):
            pieces.append(text[cursor : token.start])
            pieces.append(_boundary_text(token))
            cursor = token.end
            index += 1
            continue
        end = index
        while end < len(tokens) and not _is_boundary(tokens, end):
            end += 1
        clause_tokens = tokens[index:end]
        pieces.append(text[cursor : clause_tokens[0].start])
        pieces.append(_translate_clause(clause_tokens, unmapped_list, counters))
        cursor = clause_tokens[-1].end
        index = end
    pieces.append(text[cursor:])
    cleaned = _clean_output("".join(pieces))
    return EnglishTranslation(
        text=cleaned,
        unmapped=tuple(dict.fromkeys(unmapped_list)),
        unmapped_count=counters.unmapped,
        translated_words=counters.translated,
        english_words=counters.english,
    )
