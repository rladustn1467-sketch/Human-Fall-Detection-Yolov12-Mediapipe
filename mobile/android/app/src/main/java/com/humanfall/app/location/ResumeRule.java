package com.humanfall.app.location;

/**
 * What to do with this phone's location sharing when the app is opened (or comes back), from what the server and the
 * phone know. Plain Java so every case is unit tested (ResumeRuleTest).
 *
 * User decision 2026-11-11: when sharing was on, the login is valid, the permissions are there and the phone is not a
 * fall detector, sharing goes on by itself. It is never turned back on after the person turned it off or after
 * logout, withdrawal, leaving or removal from the group (those end it: wanted = false, or the server no longer has
 * the share for this login).
 */
public final class ResumeRule {
    public enum Action {
        NONE,            // 그대로
        RESUME,          // 휴대폰 서비스를 다시 시작 (앱 화면이 열려 있을 때만 부름)
        END_LOCAL,       // 서버는 이미 끝냄 (로그아웃·탈퇴·나가기·내보내짐·다른 기기): 휴대폰만 멈춤
        END_AND_DELETE,  // 이 휴대폰에서 끝내야 함 (권한 없음·감지 기기·본인이 끔): 휴대폰을 멈추고 서버 위치도 지움
    }

    private ResumeRule() {
    }

    /**
     * @param serverSharing the server has a share for this person
     * @param thisDevice    ...and it belongs to this login (this phone)
     * @param wanted        the person turned sharing on on this phone and nothing ended it since
     * @param running       the location service runs now
     * @param permissionsOk location (precise or approximate) and, on Android 13+, notification permission
     * @param detector      this phone is connected as a fall detector
     */
    public static Action decide(boolean serverSharing, boolean thisDevice, boolean wanted, boolean running,
                                boolean permissionsOk, boolean detector) {
        boolean mine = serverSharing && thisDevice;
        if (!wanted) return mine ? Action.END_AND_DELETE : (running ? Action.END_LOCAL : Action.NONE);
        if (!mine) return Action.END_LOCAL;
        if (detector || !permissionsOk) return Action.END_AND_DELETE;
        return running ? Action.NONE : Action.RESUME;
    }
}
