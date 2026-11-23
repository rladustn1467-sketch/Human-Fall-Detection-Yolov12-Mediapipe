package com.humanfall.app.detect;

import static org.junit.Assert.assertEquals;
import static org.junit.Assert.assertNull;

import org.junit.Test;

/** VoiceHelper.parse: only 네 / 아니요 / 모르겠어요 / 도와줘 are understood (6단계). */
public class VoiceHelperTest {
    @Test
    public void yes() {
        for (String s : new String[]{"네", "네네", "예", "응", "그래요", "맞아요"}) assertEquals(s, "yes", VoiceHelper.parse(s));
    }

    @Test
    public void no() {
        for (String s : new String[]{"아니요", "아니", "아뇨", "안 아파요", "어 아니요", "네 아니요", "없어요", "도움 필요 없어요"}) assertEquals(s, "no", VoiceHelper.parse(s));
    }

    @Test
    public void unknown() {
        for (String s : new String[]{"모르겠어요", "몰라", "잘 모르겠네", "글쎄요"}) assertEquals(s, "unknown", VoiceHelper.parse(s));
    }

    @Test
    public void helpWinsOverEverything() {
        for (String s : new String[]{"도와줘", "도와주세요", "살려 주세요", "아니 도와줘", "네 도와줘"}) assertEquals(s, "help", VoiceHelper.parse(s));
    }

    @Test
    public void otherWordsAreNotAnswers() {
        assertNull(VoiceHelper.parse(null));
        assertNull(VoiceHelper.parse(""));
        assertNull(VoiceHelper.parse("어지러워요"));   // '어'로 시작해도 네가 아님 (못 알아들음 → 한 번 더 묻거나 버튼)
        assertNull(VoiceHelper.parse("배고파"));
    }
}
