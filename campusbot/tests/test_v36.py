"""v3.6: students type Telugu/Tamil/Hindi mixed with English in ENGLISH letters (Tenglish, Tanglish, Hinglish), and
the bot answers the same way (never in native script); 🌐 language setting; 🎤 voice questions; 💬 follow-ups."""

from conftest import ADMIN, STUDENT, make_file
from fakes import FakeAI

from campusbot.core import Brain, SendDoc, Text, User
from campusbot.i18n import ai_language, detect

IR_NOTES = """Module 1. Information retrieval is the process of finding documents of an unstructured nature that
satisfy an information need from within large collections. Examples: web search engines, digital libraries.
Precision and recall measure how good the results are. TF-IDF weighs how important a word is in a document.
""" * 2


def up(b, caption, body="", name="f.pdf"):
    return b.upload(ADMIN, make_file(name), caption, body)


def datas(reply):
    return [btn.data for row in reply.buttons for btn in row if btn.data]


class Recorder:
    """A fake chat model that remembers the system prompts it was given."""

    def __init__(self, answer="IR ante documents nundi correct info vethakadam."):
        self.systems, self.users, self.answer = [], [], answer

    def __call__(self, system, user):
        self.systems.append(system)
        self.users.append(user)
        if '"points"' in system:
            return {"points": ["IR ante information vethakadam"], "questions": ["IR ante enti?"]}
        return {"answer": self.answer, "sources": [1]}


def test_detects_mixed_languages_in_english_letters():
    assert detect("IR ante enti") == "tel" and detect("cn qb kavali") == "tel"
    assert detect("IR na enna") == "tal" and detect("dbms notes venum da") == "tal"
    assert detect("IR kya hai") == "hil" and detect("dbms qb bhejo bhai") == "hil"
    assert detect("what is information retrieval") == "en" and detect("cn qb") == "en"
    assert detect("ఐఆర్ అంటే ఏమిటి") == "te"  # native script still understood
    for code in ("tel", "tal", "hil"):
        assert "ONLY in English letters" in ai_language(code) and "Never use" in ai_language(code)


def test_tenglish_question_gets_a_tenglish_answer_in_english_letters(settings, store):
    chat = Recorder()
    b = Brain(settings, store, FakeAI(embed=False, chat=chat))
    up(b, "IR M1 - Course Material #notes", IR_NOTES)
    r = b.ask(STUDENT, "information retrieval ante enti")[0]
    assert "Tenglish" in chat.systems[-1] and "Never use Telugu script" in chat.systems[-1]
    assert r.text.startswith("🤖 <b>Mee college files nundi:</b>") and "kinda unna files" in r.text.lower()
    assert [b_.label for b_ in r.buttons[-1]] == ["Tanglish", "Hinglish", "English"]  # other ways to read it
    assert r.buttons[-2][0].data == "ax" and "Inka vivaramga cheppu" in r.buttons[-2][0].label
    tal = b.button(STUDENT, "al:tal")[1]
    assert "Tanglish" in chat.systems[-1] and "Unga college files la irundhu" in tal.text


def test_tenglish_search_words_are_ignored_and_replies_stay_in_english_letters(settings, store):
    b = Brain(settings, store, FakeAI(embed=False))
    up(b, "CN question bank #qb")
    r = b.text(STUDENT, "cn qb kavali")[0]
    assert isinstance(r, SendDoc) and r.doc.id == 1
    none = b.text(STUDENT, "quantum physics kavali")[0]
    assert "inka upload cheyaledu" in none.text  # Tenglish, English letters
    assert not any("ఀ" <= ch <= "౿" for ch in none.text)  # no Telugu script at all


def test_language_setting_wins_over_how_they_type(settings, store):
    chat = Recorder()
    b = Brain(settings, store, FakeAI(embed=False, chat=chat))
    up(b, "IR M1 - Course Material #notes", IR_NOTES)
    b.text(STUDENT, "24JUCS224")
    me = b.text(STUDENT, "🪪 My ID")[0]
    assert "lm" in datas(me)
    menu = b.button(STUDENT, "lm")[0]
    assert datas(menu) == ["lp:auto", "lp:en", "lp:tel", "lp:tal", "lp:hil"]
    saved = b.button(STUDENT, "lp:tel")[1]
    assert "Tenglish" in saved.text and store.profile(STUDENT.id).lang_pref == "tel"
    b.ask(STUDENT, "what is information retrieval in simple words")  # typed in English…
    assert "Tenglish" in chat.systems[-1]  # …but they chose Tenglish
    b.button(STUDENT, "lp:auto")
    b.ask(STUDENT, "what is information retrieval in simple words")
    assert "Write the answer in English" in chat.systems[-1]
    assert "out of date" in b.button(STUDENT, "lp:klingon")[0].text


def test_key_points_and_notices_in_mixed_languages(settings, store):
    chat = Recorder()
    b = Brain(settings, store, FakeAI(embed=False, chat=chat))
    up(b, "IR M1 - Course Material #notes", IR_NOTES)
    kp = b.button(STUDENT, "kp:1:hil")[0]
    assert "Hinglish" in chat.systems[-1] and "Main points: IR M1" in kp.text
    assert [x.data for x in kp.buttons[-1]] == ["kp:1:tel", "kp:1:tal", "kp:1:en"]
    b.ai._chat = lambda system, user: {"tel": "CIA 1 Monday ki postpone ayindi"}
    out = b.translate("CIA 1 postponed to Monday", {"tel"})
    assert out == {"tel": "CIA 1 Monday ki postpone ayindi"}


def _voice_ai(chat, heard):
    ai = FakeAI(embed=False, chat=chat, ocr_text="")
    ai.transcribe = lambda data, mime: heard
    return ai


def test_voice_question_goes_to_ask_mode(settings, store):
    chat = Recorder()
    b = Brain(settings, store, _voice_ai(chat, "IR ante enti?"))
    up(b, "IR M1 - Course Material #notes", IR_NOTES)
    out = b.voice(STUDENT, b"OggS...", "audio/ogg")
    assert out[0].text == "🎤 Vinnadi: <i>IR ante enti?</i>"
    assert "Mee college files nundi" in out[1].text and "Tenglish" in chat.systems[-1]


def test_voice_search_finds_the_file(settings, store):
    b = Brain(settings, store, _voice_ai(Recorder(), "CN question bank venum"))
    up(b, "CN question bank #qb")
    out = b.voice(STUDENT, b"OggS...")
    assert "Ketadhu" in out[0].text and isinstance(out[1], SendDoc) and out[1].doc.id == 1


def test_voice_when_ai_is_off_or_cannot_hear(settings, store):
    off = Brain(settings, store, FakeAI(embed=False))
    assert "aren't switched on" in off.voice(STUDENT, b"x")[0].text
    deaf = Brain(settings, store, _voice_ai(Recorder(), None))
    assert "couldn't understand" in deaf.voice(STUDENT, b"x")[0].text


def test_follow_up_continues_the_same_topic(settings, store):
    chat = Recorder()
    b = Brain(settings, store, FakeAI(embed=False, chat=chat))
    up(b, "IR M1 - Course Material #notes", IR_NOTES)
    up(b, "CN question bank #qb")
    b.ask(STUDENT, "what is information retrieval")
    r = b.text(STUDENT, "inka vivaramga cheppu")[0]  # not a file search
    assert "Earlier question: what is information retrieval" in chat.users[-1] and "Earlier answer:" in chat.users[-1]
    assert "Mee college files nundi" in r.text
    more = b.button(STUDENT, "ax")
    assert "Explain this in more detail" in chat.users[-1] and "Mee college files nundi" in more[1].text
    assert isinstance(b.text(STUDENT, "cn qb")[0], SendDoc)  # an ordinary search is still a search
    assert "out of date" in b.button(User(77), "ax")[0].text


def test_follow_up_only_right_after_an_answer(settings, store):
    chat = Recorder()
    b = Brain(settings, store, FakeAI(embed=False, chat=chat))
    up(b, "Explain more about sorting #notes", "bubble sort merge sort quick sort " * 20)
    r = b.text(STUDENT, "explain more")[0]  # no answer before: it's just a search
    assert not chat.users and isinstance(r, (SendDoc, Text))
    assert b.is_follow_up("example?") and b.is_follow_up("inka cheppu") and not b.is_follow_up("cn qb")
