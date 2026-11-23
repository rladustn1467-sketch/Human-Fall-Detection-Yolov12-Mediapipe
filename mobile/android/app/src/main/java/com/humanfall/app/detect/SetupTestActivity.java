package com.humanfall.app.detect;

import android.Manifest;
import android.content.ActivityNotFoundException;
import android.content.Intent;
import android.content.pm.PackageManager;
import android.graphics.Bitmap;
import android.graphics.BitmapFactory;
import android.graphics.Color;
import android.graphics.Matrix;
import android.graphics.drawable.GradientDrawable;
import android.net.Uri;
import android.os.Build;
import android.os.Bundle;
import android.os.Handler;
import android.os.Looper;
import android.os.PowerManager;
import android.provider.Settings;
import android.util.Log;
import android.util.Size;
import android.view.View;
import android.widget.Button;
import android.widget.ImageView;
import android.widget.LinearLayout;
import android.widget.ScrollView;
import android.widget.TextView;
import androidx.activity.OnBackPressedCallback;
import androidx.appcompat.app.AppCompatActivity;
import androidx.camera.core.CameraSelector;
import androidx.camera.core.ImageAnalysis;
import androidx.camera.core.ImageProxy;
import androidx.camera.core.resolutionselector.ResolutionSelector;
import androidx.camera.core.resolutionselector.ResolutionStrategy;
import androidx.camera.lifecycle.ProcessCameraProvider;
import androidx.core.app.ActivityCompat;
import androidx.core.content.ContextCompat;
import androidx.core.graphics.Insets;
import androidx.core.view.ViewCompat;
import androidx.core.view.WindowInsetsCompat;
import com.google.common.util.concurrent.ListenableFuture;
import com.humanfall.app.BuildConfig;
import java.io.File;
import java.nio.charset.StandardCharsets;
import java.util.Arrays;
import java.util.concurrent.ExecutorService;
import java.util.concurrent.Executors;

/**
 * The short test before this phone is connected as '이 휴대폰' (DetectorPlugin.setup), from sign-up step 4 or the
 * home screen: 1) battery restriction (explained, can be left for later), 2) is a person seen whole from where the
 * phone stands (camera, the same check as the running detector, SetupProbe). Nothing is connected here and no frame
 * leaves the phone; the web app connects after this screen answers:
 *   result "ready" + tested true   the person was seen well (3 checks in a row)
 *   result "ready" + tested false  the person chose to connect without the check
 *   result "later"                 do not connect now (sign-up still finishes; connect later from home)
 *   cancelled                      back from the first step (the web app stays where it was)
 */
public class SetupTestActivity extends AppCompatActivity {
    static final String TAG = "SetupTest";
    public static final String EXTRA_FOR = "for";   // signup | home (위쪽 안내 문구만 다름)
    public static final String RESULT = "result", TESTED = "tested";
    static final int REQ_CAMERA = 11;
    static final int GOOD_IN_A_ROW = 3;
    private static final long CHECK_EVERY_MS = 400;
    /** debug 빌드만: 이 파일에 적힌 폴더의 사진을 카메라 대신 씀 (에뮬레이터 시험, 앱 내부 저장소라 다른 앱이 못 만듦) */
    static final String TEST_FRAMES_FILE = "setup_test_frames";

    private final Handler main = new Handler(Looper.getMainLooper());
    private ExecutorService analysis;
    private volatile SetupProbe.Tester tester;   // 분석 스레드에서 만듦
    private ProcessCameraProvider provider;
    private boolean cameraWanted;
    private long nextCheckAt;
    private int goodInARow;
    private boolean finishing;
    private int step = 1;
    private boolean forSignup;

    private TextView stepTag, title, body, status, hint;
    private ImageView preview;
    private Button primary, secondary, later;

    @Override
    protected void onCreate(Bundle savedInstanceState) {
        super.onCreate(savedInstanceState);
        forSignup = "signup".equals(getIntent().getStringExtra(EXTRA_FOR));
        if (savedInstanceState != null) step = savedInstanceState.getInt("step", 1);
        analysis = Executors.newSingleThreadExecutor();
        setContentView(buildView());
        if (getSupportActionBar() != null) getSupportActionBar().hide();
        getOnBackPressedDispatcher().addCallback(this, new OnBackPressedCallback(true) {
            @Override
            public void handleOnBackPressed() {
                back();
            }
        });
        render();
    }

    @Override
    protected void onSaveInstanceState(Bundle out) {
        super.onSaveInstanceState(out);
        out.putInt("step", step);
    }

    @Override
    protected void onResume() {
        super.onResume();
        render();   // 배터리 확인 창이나 설정에서 돌아왔을 때
        if (step == 2 && hasCamera()) startCamera();
    }

    @Override
    protected void onPause() {
        super.onPause();
        stopCamera();
    }

    @Override
    protected void onDestroy() {
        stopCamera();
        final SetupProbe.Tester t = tester;
        tester = null;
        if (t != null) analysis.execute(t::close);   // 분석 중인 사진이 끝난 뒤 닫음
        analysis.shutdown();
        super.onDestroy();
    }

    // ---- 화면 ----
    /** Text and the check scroll; the buttons stay at the bottom so they do not move while the message changes. */
    private View buildView() {
        LinearLayout outer = new LinearLayout(this);
        outer.setOrientation(LinearLayout.VERTICAL);
        outer.setBackgroundColor(DetectUi.BG);
        ViewCompat.setOnApplyWindowInsetsListener(outer, (v, insets) -> {
            Insets bars = insets.getInsets(WindowInsetsCompat.Type.systemBars());
            v.setPadding(bars.left, bars.top, bars.right, bars.bottom);
            return WindowInsetsCompat.CONSUMED;
        });
        ScrollView scroll = new ScrollView(this);
        outer.addView(scroll, new LinearLayout.LayoutParams(LinearLayout.LayoutParams.MATCH_PARENT, 0, 1f));
        LinearLayout root = new LinearLayout(this);
        root.setOrientation(LinearLayout.VERTICAL);
        int pad = DetectUi.dp(this, 20);
        root.setPadding(pad, DetectUi.dp(this, 12), pad, DetectUi.dp(this, 16));
        scroll.addView(root);
        LinearLayout actions = new LinearLayout(this);
        actions.setOrientation(LinearLayout.VERTICAL);
        actions.setPadding(pad, 0, pad, DetectUi.dp(this, 20));
        actions.setClipToPadding(false);   // 버튼 그림자·둥근 모서리가 잘리지 않게
        actions.setClipChildren(false);
        outer.setClipChildren(false);
        outer.addView(actions, new LinearLayout.LayoutParams(LinearLayout.LayoutParams.MATCH_PARENT, LinearLayout.LayoutParams.WRAP_CONTENT));

        TextView backLink = DetectUi.backLink(this, "이전");
        backLink.setOnClickListener(v -> back());
        root.addView(backLink);

        stepTag = DetectUi.text(this, 13, DetectUi.PRIMARY, true);
        stepTag.setPadding(0, DetectUi.dp(this, 6), 0, 0);
        root.addView(stepTag);
        title = DetectUi.text(this, 24, DetectUi.INK, true);
        title.setPadding(0, DetectUi.dp(this, 6), 0, 0);
        root.addView(title);
        body = DetectUi.text(this, 15, DetectUi.MUTED, false);
        body.setPadding(0, DetectUi.dp(this, 10), 0, DetectUi.dp(this, 6));
        root.addView(body);

        LinearLayout card = new LinearLayout(this);
        card.setOrientation(LinearLayout.VERTICAL);
        int cp = DetectUi.dp(this, 16);
        card.setPadding(cp, cp, cp, cp);
        GradientDrawable bg = new GradientDrawable();
        bg.setCornerRadius(DetectUi.dp(this, 18));
        bg.setColor(Color.WHITE);
        card.setBackground(bg);
        LinearLayout.LayoutParams lp = new LinearLayout.LayoutParams(LinearLayout.LayoutParams.MATCH_PARENT, LinearLayout.LayoutParams.WRAP_CONTENT);
        lp.topMargin = DetectUi.dp(this, 10);
        card.setLayoutParams(lp);
        status = DetectUi.text(this, 17, DetectUi.INK, true);
        status.setAccessibilityLiveRegion(View.ACCESSIBILITY_LIVE_REGION_POLITE);
        card.addView(status);
        preview = new ImageView(this);
        preview.setAdjustViewBounds(true);
        preview.setMaxHeight(DetectUi.dp(this, 260));
        preview.setPadding(0, DetectUi.dp(this, 10), 0, 0);
        preview.setContentDescription("사람과 배경을 가린 미리보기. 이 휴대폰에서만 보이고 저장하지 않아요.");
        card.addView(preview);
        root.addView(card);
        hint = DetectUi.text(this, 14, DetectUi.MUTED, false);
        hint.setPadding(0, DetectUi.dp(this, 12), 0, 0);
        root.addView(hint);

        primary = DetectUi.button(this, "", true);
        actions.addView(primary);
        secondary = DetectUi.button(this, "", false);
        actions.addView(secondary);
        later = DetectUi.button(this, "나중에 연결할게요", false);
        later.setOnClickListener(v -> done("later", false));
        actions.addView(later);
        return outer;
    }

    private void render() {
        if (finishing) return;
        String where = forSignup ? "회원가입 마지막 단계 · " : "";
        if (step == 1) {
            boolean exempt = batteryExempt();
            stepTag.setText(where + "이 휴대폰 연결 1/2");
            title.setText("배터리 제한 풀기");
            body.setText("휴대폰은 배터리를 아끼려고 오래 켜 둔 앱을 멈추기도 해요. 낙상 감지는 화면이 꺼진 채로 계속 돌아야 해서, "
                    + "이 앱은 배터리 제한에서 빼 두는 게 좋아요.\n\n아래 버튼을 누르고 '허용'을 고르면 돼요.");
            status.setText(exempt ? "✓ 배터리 제한이 풀려 있어요" : "아직 배터리 제한이 걸려 있어요");
            status.setTextColor(exempt ? DetectUi.OK : DetectUi.INK);
            preview.setVisibility(View.GONE);
            primary.setText(exempt ? "다음" : "배터리 제한 해제하기");
            primary.setOnClickListener(v -> {
                if (batteryExempt()) toStep2();
                else askBatteryExemption();
            });
            secondary.setVisibility(exempt ? View.GONE : View.VISIBLE);
            secondary.setText("나중에 할게요 · 다음으로");
            secondary.setOnClickListener(v -> toStep2());
            later.setVisibility(View.GONE);
            hint.setText("갤럭시 등 일부 휴대폰은 설정 → 애플리케이션 → 이 앱 → 배터리에서 '제한 없음'도 골라 주세요. 나중에 홈의 '이 휴대폰' 카드에서도 할 수 있어요.");
            return;
        }
        stepTag.setText(where + "이 휴대폰 연결 2/2");
        title.setText("사람이 잘 보이는지 확인");
        body.setText("휴대폰을 감지할 곳에 세워 두고 충전기를 꽂아 주세요. 그다음 카메라 앞에 서서 머리부터 발까지 보이게 해 주세요. "
                + "잘 보이면 자동으로 연결돼요.");
        later.setVisibility(View.VISIBLE);
        secondary.setVisibility(View.VISIBLE);
        secondary.setText("확인 건너뛰고 연결하기");
        secondary.setOnClickListener(v -> done("ready", false));
        hint.setText("사람이 없어 지금 확인하기 어렵다면 '확인 건너뛰고 연결하기'를 눌러 주세요. 감지는 바로 시작되고, 자리는 나중에 홈의 '이 휴대폰' → 상태 보기에서 확인할 수 있어요.");
        if (!hasCamera()) {
            status.setText("카메라 권한이 필요해요");
            status.setTextColor(DetectUi.STOP);
            preview.setVisibility(View.GONE);
            primary.setVisibility(View.VISIBLE);
            primary.setText("카메라 권한 허용하기");
            primary.setOnClickListener(v -> askCamera());
            return;
        }
        primary.setVisibility(View.GONE);
        if (status.getText().length() == 0 || "카메라 권한이 필요해요".contentEquals(status.getText())) {
            status.setText("카메라를 켜는 중…");
            status.setTextColor(DetectUi.INK);
        }
    }

    private void toStep2() {
        step = 2;
        status.setText("");
        render();
        if (hasCamera()) startCamera();
        else askCamera();
    }

    private void back() {
        if (finishing) return;
        if (step == 2) {
            stopCamera();
            step = 1;
            goodInARow = 0;
            render();
            return;
        }
        setResult(RESULT_CANCELED);
        finish();
    }

    private void done(String result, boolean tested) {
        if (finishing) return;
        finishing = true;
        stopCamera();
        Log.i(TAG, "테스트 끝: " + result + (tested ? " (사람이 잘 보임)" : ""));
        setResult(RESULT_OK, new Intent().putExtra(RESULT, result).putExtra(TESTED, tested));
        finish();
    }

    // ---- 배터리 ----
    private boolean batteryExempt() {
        return getSystemService(PowerManager.class).isIgnoringBatteryOptimizations(getPackageName());
    }

    private void askBatteryExemption() {
        try {
            startActivity(new Intent(Settings.ACTION_REQUEST_IGNORE_BATTERY_OPTIMIZATIONS, Uri.fromParts("package", getPackageName(), null)));
        } catch (ActivityNotFoundException e) {   // 이 창이 없는 휴대폰: 배터리 설정 목록
            try {
                startActivity(new Intent(Settings.ACTION_IGNORE_BATTERY_OPTIMIZATION_SETTINGS));
            } catch (ActivityNotFoundException e2) {
                startActivity(new Intent(Settings.ACTION_APPLICATION_DETAILS_SETTINGS, Uri.fromParts("package", getPackageName(), null)));
            }
        }
    }

    // ---- 카메라 ----
    private boolean hasCamera() {
        return ContextCompat.checkSelfPermission(this, Manifest.permission.CAMERA) == PackageManager.PERMISSION_GRANTED;
    }

    private void askCamera() {
        android.content.SharedPreferences ui = getSharedPreferences("fd_detect_ui", MODE_PRIVATE);
        if (!ActivityCompat.shouldShowRequestPermissionRationale(this, Manifest.permission.CAMERA) && ui.getBoolean("asked", false)) {
            // '다시 묻지 않음'으로 거절한 경우: 설정 화면에서만 허용할 수 있음 (감지 화면과 같은 기록)
            startActivity(new Intent(Settings.ACTION_APPLICATION_DETAILS_SETTINGS, Uri.fromParts("package", getPackageName(), null)));
            return;
        }
        ui.edit().putBoolean("asked", true).apply();
        String[] perms = Build.VERSION.SDK_INT >= 33
                ? new String[]{Manifest.permission.CAMERA, Manifest.permission.POST_NOTIFICATIONS}
                : new String[]{Manifest.permission.CAMERA};
        ActivityCompat.requestPermissions(this, perms, REQ_CAMERA);
    }

    @Override
    public void onRequestPermissionsResult(int requestCode, String[] permissions, int[] grantResults) {
        super.onRequestPermissionsResult(requestCode, permissions, grantResults);
        if (requestCode != REQ_CAMERA) return;
        render();
        if (hasCamera() && step == 2) startCamera();
    }

    private void startCamera() {
        if (cameraWanted || finishing) return;
        cameraWanted = true;
        goodInARow = 0;
        File frames = BuildConfig.DEBUG ? testFrames() : null;
        if (frames != null) {
            startTestFrames(frames);
            return;
        }
        ListenableFuture<ProcessCameraProvider> future = ProcessCameraProvider.getInstance(this);
        future.addListener(() -> {
            try {
                provider = future.get();
                if (!cameraWanted) return;
                ImageAnalysis a = new ImageAnalysis.Builder()
                        .setResolutionSelector(new ResolutionSelector.Builder().setResolutionStrategy(
                                new ResolutionStrategy(new Size(640, 480), ResolutionStrategy.FALLBACK_RULE_CLOSEST_HIGHER_THEN_LOWER)).build())
                        .setBackpressureStrategy(ImageAnalysis.STRATEGY_KEEP_ONLY_LATEST)
                        .setOutputImageFormat(ImageAnalysis.OUTPUT_IMAGE_FORMAT_RGBA_8888)
                        .setTargetRotation(getWindowManager().getDefaultDisplay().getRotation())
                        .build();
                a.setAnalyzer(analysis, this::analyze);
                CameraSelector selector = provider.hasCamera(CameraSelector.DEFAULT_BACK_CAMERA)
                        ? CameraSelector.DEFAULT_BACK_CAMERA : CameraSelector.DEFAULT_FRONT_CAMERA;
                provider.unbindAll();
                provider.bindToLifecycle(this, selector, a);
                Log.i(TAG, "테스트 카메라 켬");
            } catch (Exception e) {
                Log.e(TAG, "카메라를 사용할 수 없음", e);
                cameraWanted = false;
                showResult(null, null, "카메라를 쓸 수 없어요. 다른 앱이 카메라를 쓰고 있는지 확인해 주세요.");
            }
        }, ContextCompat.getMainExecutor(this));
    }

    private void stopCamera() {
        cameraWanted = false;
        if (provider != null) provider.unbindAll();
    }

    private void analyze(ImageProxy proxy) {
        try {
            long now = System.currentTimeMillis();
            if (!cameraWanted || now < nextCheckAt) return;
            nextCheckAt = now + CHECK_EVERY_MS;
            Bitmap bmp = proxy.toBitmap();
            int degrees = proxy.getImageInfo().getRotationDegrees();
            if (degrees != 0) {
                Matrix m = new Matrix();
                m.postRotate(degrees);
                Bitmap rotated = Bitmap.createBitmap(bmp, 0, 0, bmp.getWidth(), bmp.getHeight(), m, true);
                bmp.recycle();
                bmp = rotated;
            }
            check(bmp, now);
        } catch (RuntimeException | OutOfMemoryError e) {
            Log.e(TAG, "테스트 사진 분석 실패", e);
        } finally {
            proxy.close();
        }
    }

    /** Analysis thread: one picture → the setup check, shown on the screen. */
    private void check(Bitmap bmp, long now) {
        try {
            if (tester == null) tester = new SetupProbe.Tester(this);
            SetupProbe.Outcome o = tester.check(bmp, now);
            main.post(() -> showResult(o.result, o.preview, null));
        } catch (RuntimeException e) {
            Log.e(TAG, "자세 인식을 할 수 없음", e);
            main.post(() -> showResult(null, null, "사람을 확인하지 못했어요. 잠시 뒤 다시 시도해 주세요."));
        } finally {
            bmp.recycle();
        }
    }

    private void showResult(SetupCheck.Result r, byte[] jpeg, String error) {
        if (finishing || step != 2 || !cameraWanted && error == null) return;
        if (jpeg != null) {
            preview.setImageBitmap(BitmapFactory.decodeByteArray(jpeg, 0, jpeg.length));
            preview.setVisibility(View.VISIBLE);
        }
        if (error != null || r == null) {
            goodInARow = 0;
            status.setText(error);
            status.setTextColor(DetectUi.STOP);
            return;
        }
        goodInARow = r == SetupCheck.Result.GOOD ? goodInARow + 1 : 0;
        if (goodInARow >= GOOD_IN_A_ROW) {
            stopCamera();
            status.setText("✓ 사람이 잘 보여요! 이 자리에서 감지를 시작할게요");
            status.setTextColor(DetectUi.OK);
            secondary.setVisibility(View.GONE);
            later.setVisibility(View.GONE);
            main.postDelayed(() -> done("ready", true), 1500);   // 결과를 읽을 시간
            return;
        }
        status.setText(r == SetupCheck.Result.GOOD ? "사람이 잘 보여요. 그대로 잠깐만 있어 주세요…" : SetupCheck.text(r));
        status.setTextColor(r == SetupCheck.Result.GOOD ? DetectUi.OK : DetectUi.STOP);
    }

    // ---- debug 빌드: 카메라 대신 사진 폴더 (에뮬레이터 시험) ----
    private File testFrames() {
        File f = new File(getFilesDir(), TEST_FRAMES_FILE);
        if (!f.isFile()) return null;
        try {
            String path = new String(java.nio.file.Files.readAllBytes(f.toPath()), StandardCharsets.UTF_8).trim();
            File dir = new File(path);
            return dir.isDirectory() ? dir : null;
        } catch (java.io.IOException e) {
            return null;
        }
    }

    private void startTestFrames(File dir) {
        File[] files = dir.listFiles((d, n) -> n.toLowerCase().matches(".*\\.(jpg|jpeg|png)$"));
        if (files == null || files.length == 0) return;
        Arrays.sort(files);
        Log.i(TAG, "시험용 사진으로 테스트 (" + files.length + "장, 카메라 대신)");
        final int[] next = {0};
        Runnable feed = new Runnable() {
            @Override
            public void run() {
                if (!cameraWanted || finishing) return;
                File f = files[next[0]++ % files.length];
                analysis.execute(() -> {
                    Bitmap bmp = BitmapFactory.decodeFile(f.getAbsolutePath());
                    if (bmp != null && cameraWanted) check(bmp, System.currentTimeMillis());
                });
                main.postDelayed(this, CHECK_EVERY_MS);
            }
        };
        main.post(feed);
    }
}
