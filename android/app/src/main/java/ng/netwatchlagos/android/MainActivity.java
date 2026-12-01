package ng.netwatchlagos.android;

import android.app.Activity;
import android.content.Context;
import android.content.SharedPreferences;
import android.graphics.Canvas;
import android.graphics.Paint;
import android.graphics.RectF;
import android.graphics.drawable.GradientDrawable;
import android.net.ConnectivityManager;
import android.net.Network;
import android.net.NetworkCapabilities;
import android.os.Build;
import android.os.Bundle;
import android.os.Handler;
import android.os.Looper;
import android.telephony.CellInfo;
import android.telephony.CellSignalStrength;
import android.telephony.SignalStrength;
import android.telephony.TelephonyCallback;
import android.telephony.TelephonyManager;
import android.text.InputType;
import android.util.TypedValue;
import android.view.Gravity;
import android.view.View;
import android.view.ViewGroup;
import android.view.Window;
import android.widget.Button;
import android.widget.CheckBox;
import android.widget.EditText;
import android.widget.LinearLayout;
import android.widget.RadioButton;
import android.widget.RadioGroup;
import android.widget.ScrollView;
import android.widget.Spinner;
import android.widget.ArrayAdapter;
import android.widget.TextView;

import org.json.JSONObject;

import androidx.work.BackoffPolicy;
import androidx.work.Constraints;
import androidx.work.Data;
import androidx.work.NetworkType;
import androidx.work.OneTimeWorkRequest;
import androidx.work.WorkManager;

import java.io.ByteArrayOutputStream;
import java.io.InputStream;
import java.io.OutputStream;
import java.net.HttpURLConnection;
import java.net.URL;
import java.net.URLEncoder;
import java.nio.charset.StandardCharsets;
import java.time.Instant;
import java.util.List;
import java.util.concurrent.ExecutorService;
import java.util.concurrent.Executors;
import java.util.concurrent.TimeUnit;

public final class MainActivity extends Activity {
    private static final String PREFS = "netwatch_android";
    private static final String DEFAULT_API = "http://10.0.2.2:8000";
    private static final String[] CARRIERS = {"MTN", "Airtel", "Glo", "T2"};
    private static final String[] ISSUES = {
            "Working normally", "No signal", "No data", "Both", "Slow or weak"
    };
    private static final String[] ISSUE_KEYS = {"working", "no_signal", "no_data", "both", "weak"};

    private int background;
    private int surface;
    private int surfaceAlt;
    private int ink;
    private int secondary;
    private int muted;
    private int accent;
    private int border;
    private int danger;
    private int warning;

    private final ExecutorService io = Executors.newSingleThreadExecutor();
    private final Handler mainHandler = new Handler(Looper.getMainLooper());
    private final Runnable signalSampleTask = new Runnable() {
        @Override
        public void run() {
            if (screen == 0 && autoShare != null && autoShare.isChecked()) queueSignalObservation();
            mainHandler.postDelayed(this, TimeUnit.HOURS.toMillis(1));
        }
    };
    private TelephonyManager telephony;
    private TelephonyCallback signalCallback;
    private ConnectivityManager connectivity;
    private boolean networkCallbackRegistered;
    private SignalReading reading = SignalReading.unavailable();
    private String internetLabel = "Checking internet connection";
    private String internetTransport = "other";
    private boolean internetValidated;
    private String apiAddress = DEFAULT_API;
    private String lastArea = "";
    private int screen = 0;

    private TextView signalTitle;
    private TextView signalDetail;
    private TextView internetStatus;
    private TextView reportSignalDetail;
    private SignalBarsView signalBars;
    private EditText homeAreaInput;
    private EditText reportAreaInput;
    private EditText apiInput;
    private Spinner homeCarrier;
    private Spinner reportCarrier;
    private RadioGroup issueGroup;
    private TextView checkResult;
    private TextView reportFeedback;
    private Button checkButton;
    private Button reportButton;
    private CheckBox autoShare;

    @Override
    protected void onCreate(Bundle savedInstanceState) {
        super.onCreate(savedInstanceState);
        chooseColors();
        setWindowColors();

        SharedPreferences preferences = getSharedPreferences(PREFS, MODE_PRIVATE);
        apiAddress = preferences.getString("api_address", DEFAULT_API);

        telephony = (TelephonyManager) getSystemService(Context.TELEPHONY_SERVICE);
        connectivity = (ConnectivityManager) getSystemService(Context.CONNECTIVITY_SERVICE);
        showHome();
        refreshSignal();
    }

    @Override
    protected void onResume() {
        super.onResume();
        startSignalUpdates();
        startNetworkUpdates();
        refreshSignal();
        refreshNetworkState();
        startAutomaticSamples();
    }

    @Override
    protected void onPause() {
        stopAutomaticSamples();
        stopSignalUpdates();
        stopNetworkUpdates();
        super.onPause();
    }

    @Override
    protected void onDestroy() {
        stopAutomaticSamples();
        io.shutdownNow();
        super.onDestroy();
    }

    private void chooseColors() {
        boolean night = (getResources().getConfiguration().uiMode
                & android.content.res.Configuration.UI_MODE_NIGHT_MASK)
                == android.content.res.Configuration.UI_MODE_NIGHT_YES;
        background = color(night ? "#111B1C" : "#F3F6F3");
        surface = color(night ? "#192728" : "#FFFFFF");
        surfaceAlt = color(night ? "#223233" : "#E8EFEB");
        ink = color(night ? "#F3F7F4" : "#16363A");
        secondary = color(night ? "#CAD8D3" : "#36575A");
        muted = color(night ? "#B4C6C1" : "#486166");
        accent = color(night ? "#73D9B0" : "#0B6759");
        border = color(night ? "#354A49" : "#CFDAD4");
        danger = color(night ? "#FF9B8D" : "#A52E2C");
        warning = color(night ? "#F4C46D" : "#775000");
    }

    private int color(String hex) {
        return android.graphics.Color.parseColor(hex);
    }

    private void setWindowColors() {
        Window window = getWindow();
        window.setStatusBarColor(background);
        window.setNavigationBarColor(background);
        if (Build.VERSION.SDK_INT >= 30) {
            android.view.WindowInsetsController controller = window.getInsetsController();
            if (controller != null) {
                boolean light = background == color("#F3F6F3");
                controller.setSystemBarsAppearance(
                        light ? android.view.WindowInsetsController.APPEARANCE_LIGHT_STATUS_BARS
                                | android.view.WindowInsetsController.APPEARANCE_LIGHT_NAVIGATION_BARS : 0,
                        android.view.WindowInsetsController.APPEARANCE_LIGHT_STATUS_BARS
                                | android.view.WindowInsetsController.APPEARANCE_LIGHT_NAVIGATION_BARS);
            }
        } else if (Build.VERSION.SDK_INT >= 26) {
            window.getDecorView().setSystemUiVisibility(
                    background == color("#F3F6F3")
                            ? View.SYSTEM_UI_FLAG_LIGHT_STATUS_BAR | View.SYSTEM_UI_FLAG_LIGHT_NAVIGATION_BAR
                            : 0);
        }
    }

    private LinearLayout createPage() {
        ScrollView scroll = new ScrollView(this);
        scroll.setFillViewport(true);
        scroll.setBackgroundColor(background);
        LinearLayout page = new LinearLayout(this);
        page.setOrientation(LinearLayout.VERTICAL);
        page.setPadding(dp(20), dp(18), dp(20), dp(32));
        scroll.addView(page, new ScrollView.LayoutParams(
                ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.WRAP_CONTENT));
        setContentView(scroll);
        return page;
    }

    private void showHome() {
        screen = 0;
        LinearLayout page = createPage();
        addText(page, "NETWATCH  LAGOS", 13, accent, true, 0, 12);
        addText(page, "Know what your phone sees", 30, ink, true, 0, 6);
        addText(page, "A live radio reading and reports from nearby users.", 16, secondary, false, 0, 22);

        LinearLayout signalCard = card(page);
        addText(signalCard, "MOBILE SIGNAL", 12, muted, true, 0, 12);
        LinearLayout signalRow = new LinearLayout(this);
        signalRow.setGravity(Gravity.CENTER_VERTICAL);
        signalBars = new SignalBarsView(this);
        signalRow.addView(signalBars, new LinearLayout.LayoutParams(dp(50), dp(44)));
        LinearLayout signalCopy = new LinearLayout(this);
        signalCopy.setOrientation(LinearLayout.VERTICAL);
        signalCopy.setPadding(dp(14), 0, 0, 0);
        signalTitle = addText(signalCopy, signalLabel(reading), 22, ink, true, 0, 3);
        signalDetail = addText(signalCopy, signalDetail(reading), 15, secondary, false, 0, 0);
        signalRow.addView(signalCopy, new LinearLayout.LayoutParams(0, ViewGroup.LayoutParams.WRAP_CONTENT, 1));
        signalCard.addView(signalRow, fullWidth());
        addText(signalCard, "Android reading from the mobile radio. It does not measure internet speed.",
                14, muted, false, 14, 0);

        internetStatus = addText(page, internetLabel, 14, secondary, false, 10, 24);

        Button report = addButton(page, "Report how service works here", true);
        report.setOnClickListener(view -> showReport());

        addText(page, "CHECK AN AREA", 12, accent, true, 0, 10);
        LinearLayout checkCard = card(page);
        homeAreaInput = addInput(checkCard, "Area in Lagos", InputType.TYPE_CLASS_TEXT | InputType.TYPE_TEXT_FLAG_CAP_WORDS);
        homeAreaInput.setText(lastArea);
        homeCarrier = addCarrierSpinner(checkCard);
        checkButton = addButton(checkCard, "Check reports", true);
        checkButton.setOnClickListener(view -> checkArea());
        checkResult = addText(checkCard, "", 15, secondary, false, 10, 0);
        checkResult.setVisibility(View.GONE);

        autoShare = new CheckBox(this);
        autoShare.setText("Share one signal reading each hour while the app is open");
        autoShare.setTextSize(TypedValue.COMPLEX_UNIT_SP, 15);
        autoShare.setTextColor(ink);
        autoShare.setButtonTintList(new android.content.res.ColorStateList(
                new int[][]{new int[]{android.R.attr.state_checked}, new int[]{}},
                new int[]{accent, muted}));
        autoShare.setChecked(getSharedPreferences(PREFS, MODE_PRIVATE)
                .getBoolean("auto_share_signal", false));
        checkCard.addView(autoShare, fullWidth());
        addText(checkCard, "These readings stay separate from service reports.", 13, muted, false, 0, 0);
        addText(page, "Offline reports send when a connection returns.", 13, muted, false, 0, 12);
        autoShare.setOnCheckedChangeListener((button, checked) -> {
            getSharedPreferences(PREFS, MODE_PRIVATE).edit()
                    .putBoolean("auto_share_signal", checked).apply();
            if (checked) {
                queueSignalObservation();
                startAutomaticSamples();
            } else {
                stopAutomaticSamples();
            }
        });

        addText(page, "API SERVER", 12, muted, true, 0, 8);
        LinearLayout apiRow = new LinearLayout(this);
        apiRow.setGravity(Gravity.CENTER_VERTICAL);
        apiInput = new EditText(this);
        apiInput.setSingleLine(true);
        apiInput.setTextSize(TypedValue.COMPLEX_UNIT_SP, 14);
        apiInput.setTextColor(ink);
        apiInput.setHintTextColor(muted);
        apiInput.setHint("For emulator use http://10.0.2.2:8000");
        apiInput.setInputType(InputType.TYPE_CLASS_TEXT | InputType.TYPE_TEXT_VARIATION_URI);
        apiInput.setPadding(dp(12), 0, dp(12), 0);
        apiInput.setMinHeight(dp(52));
        apiInput.setBackground(roundDrawable(surface, border, 1, 12));
        apiInput.setText(apiAddress);
        apiRow.addView(apiInput, new LinearLayout.LayoutParams(0, dp(54), 1));
        Button save = new Button(this);
        save.setText("Save");
        save.setAllCaps(false);
        save.setMinHeight(dp(48));
        save.setTextColor(accent);
        save.setOnClickListener(view -> saveApiAddress());
        apiRow.addView(save, new LinearLayout.LayoutParams(dp(72), dp(54)));
        page.addView(apiRow, fullWidth());
        addText(page, "Phone readings are sent with reports or when you turn on sharing.", 13, muted, false, 0, 0);

        updateSignalViews();
        updateNetworkViews();
        startAutomaticSamples();
    }

    private void showReport() {
        stopAutomaticSamples();
        screen = 1;
        LinearLayout page = createPage();
        Button back = addButton(page, "Back", false);
        back.setGravity(Gravity.START | Gravity.CENTER_VERTICAL);
        back.setOnClickListener(view -> showHome());
        addText(page, "REPORT A SERVICE OBSERVATION", 12, accent, true, 0, 10);
        addText(page, "What happened here?", 28, ink, true, 0, 8);
        addText(page, "Choose a carrier, describe the service and enter an area.", 16, secondary, false, 0, 18);

        LinearLayout formCard = card(page);
        addText(formCard, "CARRIER", 12, muted, true, 0, 6);
        reportCarrier = addCarrierSpinner(formCard);
        addText(formCard, "SERVICE", 12, muted, true, 16, 6);
        issueGroup = new RadioGroup(this);
        issueGroup.setOrientation(RadioGroup.VERTICAL);
        issueGroup.setPadding(0, 0, 0, 0);
        for (int i = 0; i < ISSUES.length; i++) {
            RadioButton option = new RadioButton(this);
            option.setId(100 + i);
            option.setText(ISSUES[i]);
            option.setTextSize(TypedValue.COMPLEX_UNIT_SP, 16);
            option.setTextColor(ink);
            option.setMinHeight(dp(52));
            option.setPadding(dp(6), 0, dp(8), 0);
            option.setButtonTintList(new android.content.res.ColorStateList(
                    new int[][]{new int[]{android.R.attr.state_checked}, new int[]{}},
                    new int[]{accent, muted}));
            issueGroup.addView(option, new RadioGroup.LayoutParams(
                    ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.WRAP_CONTENT));
        }
        issueGroup.check(100);
        formCard.addView(issueGroup, fullWidth());

        addText(formCard, "AREA", 12, muted, true, 14, 6);
        reportAreaInput = addInput(formCard, "For example, Ikeja or Lekki", InputType.TYPE_CLASS_TEXT | InputType.TYPE_TEXT_FLAG_CAP_WORDS);
        reportAreaInput.setText(lastArea);

        LinearLayout readingCard = card(page);
        addText(readingCard, "PHONE READING", 12, muted, true, 0, 6);
        reportSignalDetail = addText(readingCard, signalLabel(reading) + " · " + signalDetail(reading), 16, ink, true, 0, 6);
        addText(readingCard, "Sent only with this report. You can still submit if Android has no reading.",
                14, secondary, false, 0, 0);

        reportFeedback = addText(page, "", 15, danger, true, 0, 8);
        reportFeedback.setVisibility(View.GONE);
        reportButton = addButton(page, "Send report", true);
        reportButton.setOnClickListener(view -> submitReport());
        addText(page, "The app does not ask for location access. The area is resolved when you submit.",
                13, muted, false, 8, 0);
        updateSignalViews();
    }

    private void checkArea() {
        String area = homeAreaInput.getText().toString().trim();
        if (area.isEmpty()) {
            showCheckMessage("Enter an area in Lagos.", true);
            return;
        }
        lastArea = area;
        String carrier = String.valueOf(homeCarrier.getSelectedItem());
        checkButton.setEnabled(false);
        showCheckMessage("Looking up reports…", false);
        io.execute(() -> {
            try {
                String path = "/api/v1/check?area_name=" + encode(area) + "&carrier=" + encode(carrier);
                JSONObject result = requestJson("GET", path, null, false);
                String risk = result.optString("risk_level", "unknown");
                String confidence = result.optString("confidence", "insufficient");
                int count = result.optInt("report_count", 0);
                String message;
                if (count == 0) {
                    message = "No reports yet for " + result.optString("area_name", area) + " on " + carrier + ".";
                } else {
                    message = result.optString("area_name", area) + " · " + carrier + "\n"
                            + riskLabel(risk) + "\n"
                            + count + (count == 1 ? " report" : " reports") + " · " + confidenceLabel(confidence);
                }
                String finalMessage = message;
                runOnUiThread(() -> {
                    checkButton.setEnabled(true);
                    showCheckMessage(finalMessage, false);
                });
            } catch (Exception error) {
                String message = readableError(error);
                runOnUiThread(() -> {
                    checkButton.setEnabled(true);
                    showCheckMessage(message, true);
                });
            }
        });
    }

    private void submitReport() {
        String area = reportAreaInput.getText().toString().trim();
        if (area.isEmpty()) {
            showReportMessage("Enter an area in Lagos.", true);
            return;
        }
        int checked = issueGroup.getCheckedRadioButtonId();
        int issueIndex = checked - 100;
        if (issueIndex < 0 || issueIndex >= ISSUE_KEYS.length) {
            showReportMessage("Choose how service was working.", true);
            return;
        }

        lastArea = area;
        String carrier = String.valueOf(reportCarrier.getSelectedItem());
        String issue = ISSUE_KEYS[issueIndex];
        SignalReading submittedReading = reading;
        reportButton.setEnabled(false);
        try {
            JSONObject body = new JSONObject();
            body.put("carrier", carrier);
            body.put("issue_type", issue);
            body.put("area_name", area);
            if (submittedReading.available) {
                body.put("signal_level", submittedReading.level);
                if (submittedReading.hasDbm) body.put("signal_dbm", submittedReading.dbm);
                if (!submittedReading.technology.equals("unknown")) {
                    body.put("radio_technology", submittedReading.technology);
                }
            }
            queueUpload("reports", body, true);
            reportButton.setEnabled(true);
            showReportMessage("Saved on this phone. It will send when a connection is available.", false);
        } catch (Exception error) {
            reportButton.setEnabled(true);
            showReportMessage("Could not save this report. Please try again.", true);
        }
    }

    private void queueUpload(String endpoint, JSONObject payload, boolean resolveArea) {
        String base = apiAddress.trim().replaceAll("/+$", "");
        if (!base.startsWith("http://") && !base.startsWith("https://")) {
            throw new IllegalArgumentException("API server must start with http:// or https://");
        }
        Data input = new Data.Builder()
                .putString("api_base", base)
                .putString("endpoint", endpoint)
                .putString("payload", payload.toString())
                .putBoolean("resolve_area", resolveArea)
                .build();
        Constraints constraints = new Constraints.Builder()
                .setRequiredNetworkType(NetworkType.CONNECTED)
                .build();
        OneTimeWorkRequest work = new OneTimeWorkRequest.Builder(SignalUploadWorker.class)
                .setInputData(input)
                .setConstraints(constraints)
                .setBackoffCriteria(BackoffPolicy.EXPONENTIAL, 30, TimeUnit.SECONDS)
                .build();
        WorkManager.getInstance(getApplicationContext()).enqueue(work);
    }

    private void queueSignalObservation() {
        if (screen != 0 || autoShare == null || !autoShare.isChecked()
                || homeAreaInput == null || homeCarrier == null || !reading.available) return;
        String area = homeAreaInput.getText().toString().trim();
        if (area.length() < 2) return;
        try {
            JSONObject body = new JSONObject();
            body.put("area_name", area);
            body.put("carrier", String.valueOf(homeCarrier.getSelectedItem()));
            body.put("signal_level", reading.level);
            if (reading.hasDbm) body.put("signal_dbm", reading.dbm);
            if (!reading.technology.equals("unknown")) body.put("radio_technology", reading.technology);
            body.put("internet_transport", internetTransport);
            body.put("internet_validated", internetValidated);
            body.put("observed_at", Instant.now().toString());
            queueUpload("signal-observations", body, false);
        } catch (Exception ignored) {
            // A failed optional reading must not interrupt use of the app.
        }
    }

    private void startAutomaticSamples() {
        if (screen != 0 || autoShare == null || !autoShare.isChecked()) return;
        mainHandler.removeCallbacks(signalSampleTask);
        mainHandler.postDelayed(signalSampleTask, TimeUnit.HOURS.toMillis(1));
    }

    private void stopAutomaticSamples() {
        mainHandler.removeCallbacks(signalSampleTask);
    }

    private JSONObject requestJson(String method, String path, JSONObject body, boolean androidChannel) throws Exception {
        String base = apiAddress.trim().replaceAll("/+$", "");
        if (!base.startsWith("http://") && !base.startsWith("https://")) {
            throw new IllegalArgumentException("API server must start with http:// or https://");
        }
        HttpURLConnection connection = (HttpURLConnection) new URL(base + path).openConnection();
        connection.setRequestMethod(method);
        connection.setConnectTimeout(8000);
        connection.setReadTimeout(10000);
        connection.setRequestProperty("Accept", "application/json");
        if (body != null) {
            connection.setDoOutput(true);
            connection.setRequestProperty("Content-Type", "application/json; charset=utf-8");
            if (androidChannel) connection.setRequestProperty("X-Client-Platform", "android");
            try (OutputStream output = connection.getOutputStream()) {
                output.write(body.toString().getBytes(StandardCharsets.UTF_8));
            }
        }
        int code = connection.getResponseCode();
        InputStream input = code >= 400 ? connection.getErrorStream() : connection.getInputStream();
        String response = input == null ? "{}" : readAll(input);
        connection.disconnect();
        JSONObject parsed = new JSONObject(response.isEmpty() ? "{}" : response);
        if (code >= 400) {
            Object detail = parsed.opt("detail");
            if (detail instanceof JSONObject) {
                throw new ApiException(((JSONObject) detail).optString("message", "Request failed."));
            }
            throw new ApiException(detail == null ? "Request failed with code " + code + "." : String.valueOf(detail));
        }
        return parsed;
    }

    private String readAll(InputStream input) throws Exception {
        try (InputStream source = input; ByteArrayOutputStream output = new ByteArrayOutputStream()) {
            byte[] buffer = new byte[4096];
            int count;
            while ((count = source.read(buffer)) != -1) output.write(buffer, 0, count);
            return output.toString(StandardCharsets.UTF_8.name());
        }
    }

    private String encode(String value) throws Exception {
        return URLEncoder.encode(value, StandardCharsets.UTF_8.name());
    }

    private String readableError(Exception error) {
        if (error instanceof ApiException || error instanceof IllegalArgumentException) return error.getMessage();
        if (error instanceof java.net.UnknownHostException || error instanceof java.net.ConnectException) {
            return "Could not reach the API server. Check its address and that it is running.";
        }
        return "The request failed. Check the API server and try again.";
    }

    private void saveApiAddress() {
        String candidate = apiInput.getText().toString().trim().replaceAll("/+$", "");
        if (!candidate.startsWith("http://") && !candidate.startsWith("https://")) {
            apiInput.setError("Enter an address that starts with http:// or https://");
            return;
        }
        apiAddress = candidate;
        getSharedPreferences(PREFS, MODE_PRIVATE).edit().putString("api_address", apiAddress).apply();
        android.widget.Toast.makeText(this, "API server saved", android.widget.Toast.LENGTH_SHORT).show();
    }

    private void showCheckMessage(String message, boolean error) {
        if (checkResult == null) return;
        checkResult.setText(message);
        checkResult.setTextColor(error ? danger : ink);
        checkResult.setVisibility(View.VISIBLE);
    }

    private void showReportMessage(String message, boolean error) {
        if (reportFeedback == null) return;
        reportFeedback.setText(message);
        reportFeedback.setTextColor(error ? danger : ink);
        reportFeedback.setVisibility(View.VISIBLE);
    }

    private Spinner addCarrierSpinner(LinearLayout parent) {
        Spinner spinner = new Spinner(this);
        ArrayAdapter<String> adapter = new ArrayAdapter<>(this, android.R.layout.simple_spinner_item, CARRIERS);
        adapter.setDropDownViewResource(android.R.layout.simple_spinner_dropdown_item);
        spinner.setAdapter(adapter);
        spinner.setMinimumHeight(dp(52));
        spinner.setPadding(dp(8), 0, dp(8), 0);
        LinearLayout.LayoutParams params = fullWidth();
        params.topMargin = dp(2);
        params.bottomMargin = dp(8);
        parent.addView(spinner, params);
        return spinner;
    }

    private EditText addInput(LinearLayout parent, String hint, int inputType) {
        EditText input = new EditText(this);
        input.setSingleLine(true);
        input.setTextSize(TypedValue.COMPLEX_UNIT_SP, 16);
        input.setTextColor(ink);
        input.setHintTextColor(muted);
        input.setHint(hint);
        input.setInputType(inputType);
        input.setPadding(dp(14), 0, dp(14), 0);
        input.setMinHeight(dp(52));
        input.setBackground(roundDrawable(surface, border, 1, 12));
        LinearLayout.LayoutParams params = fullWidth();
        params.bottomMargin = dp(10);
        parent.addView(input, params);
        return input;
    }

    private Button addButton(LinearLayout parent, String label, boolean primary) {
        Button button = new Button(this);
        button.setText(label);
        button.setAllCaps(false);
        button.setTextSize(TypedValue.COMPLEX_UNIT_SP, 16);
        button.setTypeface(android.graphics.Typeface.DEFAULT, android.graphics.Typeface.BOLD);
        button.setTextColor(primary ? color(isNight() ? "#10251F" : "#FFFFFF") : accent);
        button.setMinHeight(dp(52));
        button.setPadding(dp(16), 0, dp(16), 0);
        button.setBackground(roundDrawable(primary ? accent : surfaceAlt, primary ? accent : border, 1, 14));
        LinearLayout.LayoutParams params = fullWidth();
        params.topMargin = dp(10);
        params.bottomMargin = dp(8);
        parent.addView(button, params);
        return button;
    }

    private TextView addText(LinearLayout parent, String value, int size, int textColor,
                             boolean bold, int top, int bottom) {
        TextView text = new TextView(this);
        text.setText(value);
        text.setTextSize(TypedValue.COMPLEX_UNIT_SP, size);
        text.setTextColor(textColor);
        text.setGravity(Gravity.CENTER_VERTICAL);
        if (bold) text.setTypeface(android.graphics.Typeface.DEFAULT, android.graphics.Typeface.BOLD);
        text.setLineSpacing(dp(2), 1.0f);
        LinearLayout.LayoutParams params = new LinearLayout.LayoutParams(
                ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.WRAP_CONTENT);
        params.topMargin = dp(top);
        params.bottomMargin = dp(bottom);
        parent.addView(text, params);
        return text;
    }

    private LinearLayout card(LinearLayout parent) {
        LinearLayout card = new LinearLayout(this);
        card.setOrientation(LinearLayout.VERTICAL);
        card.setPadding(dp(16), dp(16), dp(16), dp(16));
        card.setBackground(roundDrawable(surface, border, 1, 18));
        LinearLayout.LayoutParams params = new LinearLayout.LayoutParams(
                ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.WRAP_CONTENT);
        params.bottomMargin = dp(18);
        parent.addView(card, params);
        return card;
    }

    private GradientDrawable roundDrawable(int fill, int outline, int outlineWidth, int radius) {
        GradientDrawable shape = new GradientDrawable();
        shape.setColor(fill);
        shape.setCornerRadius(dp(radius));
        shape.setStroke(dp(outlineWidth), outline);
        return shape;
    }

    private LinearLayout.LayoutParams fullWidth() {
        return new LinearLayout.LayoutParams(ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.WRAP_CONTENT);
    }

    private int dp(int value) {
        return Math.round(value * getResources().getDisplayMetrics().density);
    }

    private boolean isNight() {
        return (getResources().getConfiguration().uiMode
                & android.content.res.Configuration.UI_MODE_NIGHT_MASK)
                == android.content.res.Configuration.UI_MODE_NIGHT_YES;
    }

    private void startSignalUpdates() {
        if (Build.VERSION.SDK_INT < 31 || telephony == null || signalCallback != null) return;
        if (!getPackageManager().hasSystemFeature("android.hardware.telephony.radio.access")) return;
        try {
            signalCallback = new SignalListener();
            telephony.registerTelephonyCallback(getMainExecutor(), signalCallback);
        } catch (SecurityException | UnsupportedOperationException error) {
            signalCallback = null;
        }
    }

    private void stopSignalUpdates() {
        if (Build.VERSION.SDK_INT >= 31 && telephony != null && signalCallback != null) {
            try {
                telephony.unregisterTelephonyCallback(signalCallback);
            } catch (SecurityException ignored) {
                // The reading is optional. The screen keeps its last available value.
            }
            signalCallback = null;
        }
    }

    private void refreshSignal() {
        if (Build.VERSION.SDK_INT < 28 || telephony == null) return;
        try {
            SignalStrength latest = telephony.getSignalStrength();
            if (latest != null) setReading(fromSignalStrength(latest));
        } catch (SecurityException | UnsupportedOperationException ignored) {
            // Some devices do not expose telephony signal details to third party apps.
        }
    }

    private SignalReading fromSignalStrength(SignalStrength strength) {
        int level = Math.max(0, Math.min(4, strength.getLevel()));
        int dbm = 0;
        int bestLevel = -1;
        String technology = "unknown";
        boolean hasDbm = false;
        if (Build.VERSION.SDK_INT >= 29) {
            List<CellSignalStrength> strengths = strength.getCellSignalStrengths();
            for (CellSignalStrength item : strengths) {
                int value = item.getDbm();
                if (value != CellInfo.UNAVAILABLE && value <= 0 && item.getLevel() >= bestLevel) {
                    dbm = value;
                    bestLevel = item.getLevel();
                    technology = technologyName(item);
                    hasDbm = true;
                }
            }
        }
        return new SignalReading(true, level, dbm, hasDbm, technology);
    }

    private String technologyName(CellSignalStrength signal) {
        String name = signal.getClass().getSimpleName().replace("CellSignalStrength", "").toLowerCase();
        return name.isEmpty() ? "unknown" : name;
    }

    private void setReading(SignalReading value) {
        reading = value;
        runOnUiThread(this::updateSignalViews);
    }

    private void updateSignalViews() {
        if (signalTitle != null) signalTitle.setText(signalLabel(reading));
        if (signalDetail != null) signalDetail.setText(signalDetail(reading));
        if (signalBars != null) signalBars.invalidate();
        if (reportSignalDetail != null) reportSignalDetail.setText(signalLabel(reading) + " · " + signalDetail(reading));
    }

    private String signalLabel(SignalReading value) {
        if (!value.available) return "No reading yet";
        switch (value.level) {
            case 4: return "Strong signal";
            case 3: return "Good signal";
            case 2: return "Fair signal";
            case 1: return "Weak signal";
            default: return "Very weak signal";
        }
    }

    private String signalDetail(SignalReading value) {
        if (!value.available) return "This phone has no current mobile reading.";
        String measurement = value.hasDbm ? value.dbm + " dBm" : "Level " + value.level + " of 4";
        String technology = value.technology.equals("unknown") ? "" : " · " + value.technology.toUpperCase();
        return measurement + technology;
    }

    private void startNetworkUpdates() {
        if (connectivity == null || networkCallbackRegistered) return;
        try {
            connectivity.registerDefaultNetworkCallback(networkCallback);
            networkCallbackRegistered = true;
        } catch (RuntimeException ignored) {
            internetLabel = "Internet connection not available";
        }
    }

    private void stopNetworkUpdates() {
        if (connectivity != null && networkCallbackRegistered) {
            try {
                connectivity.unregisterNetworkCallback(networkCallback);
            } catch (RuntimeException ignored) {
                // The connection label can be refreshed when the screen resumes.
            }
            networkCallbackRegistered = false;
        }
    }

    private final ConnectivityManager.NetworkCallback networkCallback = new ConnectivityManager.NetworkCallback() {
        @Override
        public void onAvailable(Network network) {
            updateNetwork(network, connectivity.getNetworkCapabilities(network));
        }

        @Override
        public void onCapabilitiesChanged(Network network, NetworkCapabilities capabilities) {
            updateNetwork(network, capabilities);
        }

        @Override
        public void onLost(Network network) {
            internetLabel = "No active internet network";
            internetTransport = "none";
            internetValidated = false;
            runOnUiThread(MainActivity.this::updateNetworkViews);
        }
    };

    private void refreshNetworkState() {
        if (connectivity == null) return;
        Network active = connectivity.getActiveNetwork();
        updateNetwork(active, active == null ? null : connectivity.getNetworkCapabilities(active));
    }

    private void updateNetwork(Network network, NetworkCapabilities capabilities) {
        if (network == null || capabilities == null
                || !capabilities.hasCapability(NetworkCapabilities.NET_CAPABILITY_VALIDATED)) {
            internetLabel = "Internet connection not verified";
            internetValidated = false;
            internetTransport = network == null ? "none" : "other";
        } else if (capabilities.hasTransport(NetworkCapabilities.TRANSPORT_WIFI)) {
            internetLabel = "Internet uses Wi Fi";
            internetTransport = "wifi";
            internetValidated = true;
        } else if (capabilities.hasTransport(NetworkCapabilities.TRANSPORT_CELLULAR)) {
            internetLabel = "Internet uses mobile data";
            internetTransport = "mobile";
            internetValidated = true;
        } else if (capabilities.hasTransport(NetworkCapabilities.TRANSPORT_ETHERNET)) {
            internetLabel = "Internet uses Ethernet";
            internetTransport = "ethernet";
            internetValidated = true;
        } else {
            internetLabel = "Internet connection available";
            internetTransport = "other";
            internetValidated = true;
        }
        runOnUiThread(this::updateNetworkViews);
    }

    private void updateNetworkViews() {
        if (internetStatus != null) internetStatus.setText(internetLabel);
    }

    private final class SignalListener extends TelephonyCallback implements TelephonyCallback.SignalStrengthsListener {
        @Override
        public void onSignalStrengthsChanged(SignalStrength signalStrength) {
            if (signalStrength != null) setReading(fromSignalStrength(signalStrength));
        }
    }

    private final class SignalBarsView extends View {
        private final Paint paint = new Paint(Paint.ANTI_ALIAS_FLAG);

        SignalBarsView(Context context) {
            super(context);
            setImportantForAccessibility(View.IMPORTANT_FOR_ACCESSIBILITY_NO);
        }

        @Override
        protected void onDraw(Canvas canvas) {
            super.onDraw(canvas);
            float unit = getResources().getDisplayMetrics().density;
            float base = getHeight() - 3 * unit;
            float barWidth = 5 * unit;
            float gap = 4 * unit;
            int[] heights = {9, 15, 22, 30, 38};
            for (int index = 0; index < heights.length; index++) {
                paint.setColor(reading.available && index < reading.level ? accent : border);
                float left = index * (barWidth + gap);
                float top = base - heights[index] * unit;
                canvas.drawRoundRect(new RectF(left, top, left + barWidth, base), 2 * unit, 2 * unit, paint);
            }
        }
    }

    private String riskLabel(String risk) {
        switch (risk) {
            case "low": return "Low reported risk";
            case "medium": return "Some problems reported";
            case "high": return "High reported risk";
            default: return "Not enough reports for a risk level";
        }
    }

    private String confidenceLabel(String value) {
        switch (value) {
            case "high": return "high confidence";
            case "medium": return "medium confidence";
            case "low": return "low confidence";
            default: return "insufficient evidence";
        }
    }

    private static final class SignalReading {
        final boolean available;
        final int level;
        final int dbm;
        final boolean hasDbm;
        final String technology;

        SignalReading(boolean available, int level, int dbm, boolean hasDbm, String technology) {
            this.available = available;
            this.level = level;
            this.dbm = dbm;
            this.hasDbm = hasDbm;
            this.technology = technology;
        }

        static SignalReading unavailable() {
            return new SignalReading(false, 0, 0, false, "unknown");
        }
    }

    private static final class ApiException extends Exception {
        ApiException(String message) { super(message); }
    }
}
