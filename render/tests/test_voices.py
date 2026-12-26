"""ElevenLabs voices → Marvin records (storyrender.voices): the pure parts."""

from storyrender import voices

ROGER = {"gender": "male", "age": "middle_aged", "accent": "american", "descriptive": "classy", "use_case": "conversational", "language": "en"}


def test_a_voices_short_name_is_what_comes_before_the_description():
    assert voices.short_name("Roger - Laid-Back, Casual, Resonant") == "Roger"
    assert voices.short_name("Connery – Deep & Immersive Documentary") == "Connery"
    assert voices.short_name("Brandon") == "Brandon" and voices.short_name("") == "voice"


def test_the_slug_is_voice_and_the_name_and_a_second_of_the_same_name_gets_a_number():
    taken = {"voice-roger"}
    assert voices.slug_for("Roger - x", taken) == "voice-roger-2"
    assert voices.slug_for("Talia - Chill", taken) == "voice-talia"
    assert voices.slug_for("William Gomes Pro ElevenLabs voice", set()) == "voice-william-gomes-pro-elevenlabs-voice"


def test_the_labels_become_tags_in_a_stable_order_without_repeats():
    assert voices.tags_for(ROGER) == ["male", "middle-aged", "american", "classy", "conversational"]
    assert voices.tags_for({"gender": "male", "age": "male"}) == ["male"]
    assert voices.tags_for(None) == []


def test_the_summary_says_who_it_sounds_like_then_what_it_suits():
    assert voices.summary_for(ROGER) == "Male, middle-aged, american; conversational, classy"
    assert voices.summary_for({"use_case": "social_media"}) == "Social media"
    assert voices.summary_for({}) == ""


def test_only_voices_marvin_has_no_record_of_are_new():
    listed = [{"voice_id": "a", "name": "A"}, {"voice_id": "b", "name": "B"}, {"name": "no id"}]
    assert [v["voice_id"] for v in voices.new_voices(listed, {"a"})] == ["b"]


def test_a_blank_or_unfilled_search_is_no_search():
    assert voices.search_term("  chill ") == "chill"
    assert voices.search_term("") == "" and voices.search_term(None) == "" and voices.search_term("${inputs.search}") == ""


def test_a_list_handed_to_the_job_is_read_whether_bare_or_wrapped_and_anything_else_is_no_list():
    one = {"voice_id": "v1", "name": "Roger"}
    assert voices.listed_in({"voices": [one], "has_more": False}) == [one]  # what the action answers
    assert voices.listed_in({"ok": True, "result": {"voices": [one]}}) == [one]  # as the integrations API wraps it
    assert voices.listed_in({"voices": []}) == []  # an empty list is an answer
    for nothing in (None, "", "${steps.list.output}", [], {}, {"voices": "x"}, {"result": {"nothing": 1}}, {"result": "x"}):
        assert voices.listed_in(nothing) is None


def test_what_an_engine_keeps_about_a_voice_is_in_its_metadata_and_a_voice_from_before_still_reads():
    moved = {"metadataJson": {"elevenlabs": {"voice_id": "abc", "category": "professional"}, "trash": {"status": "draft"}}, "dataJson": {}}
    assert voices.engine_info(moved) == {"voice_id": "abc", "category": "professional"}
    before = {"dataJson": {"elevenlabs_voice_id": "old", "category": "premade"}, "metadataJson": None}
    assert voices.engine_info(before) == {"voice_id": "old", "category": "premade"}
    both = {"dataJson": {"elevenlabs_voice_id": "old"}, "metadataJson": {"elevenlabs": {"voice_id": "new"}}}
    assert voices.engine_info(both)["voice_id"] == "new"  # the metadata wins once a voice has been moved
    assert voices.engine_info({"dataJson": {"elevenlabs_voice_id": "x"}}, "another") == {"voice_id": "", "category": ""}  # another engine has its own key
    assert voices.engine_info({"metadataJson": {"elevenlabs": "not a dict"}}) == {"voice_id": "", "category": ""}
    assert voices.engine_info({}) == {"voice_id": "", "category": ""}


def test_what_speaks_a_voice_is_its_one_engine_field_and_a_voice_from_before_reads_as_it_did():
    assert voices.engine_of({"engine": "local"}) == "local" and voices.engine_of({"engine": "ElevenLabs"}) == "elevenlabs"
    assert voices.engine_of({}) == "elevenlabs" and voices.engine_of({"engine": ""}) == "elevenlabs"  # a voice with none was always an ElevenLabs voice
    assert voices.engine_of({"provider": "local", "engine": "chatterbox"}) == "local"  # before v253: `provider` said it, `engine` named the local model
    assert voices.engine_of({"provider": "local"}) == "local" and voices.engine_of({"provider": "elevenlabs"}) == "elevenlabs"
    assert voices.engine_of({"engine": "chatterbox"}) == "local"
    assert voices.engine_of({"engine": "elevenlabs", "provider": "local"}) == "elevenlabs"  # the field that is there now wins
