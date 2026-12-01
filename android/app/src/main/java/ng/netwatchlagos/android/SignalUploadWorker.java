package ng.netwatchlagos.android;

import android.content.Context;
import android.net.Uri;

import androidx.annotation.NonNull;
import androidx.work.Worker;
import androidx.work.WorkerParameters;

import org.json.JSONObject;

import java.io.ByteArrayOutputStream;
import java.io.InputStream;
import java.io.OutputStream;
import java.net.HttpURLConnection;
import java.net.URL;
import java.nio.charset.StandardCharsets;

public final class SignalUploadWorker extends Worker {
    public SignalUploadWorker(@NonNull Context context, @NonNull WorkerParameters params) {
        super(context, params);
    }

    @NonNull
    @Override
    public Result doWork() {
        String base = getInputData().getString("api_base");
        String endpoint = getInputData().getString("endpoint");
        String payload = getInputData().getString("payload");
        boolean resolveArea = getInputData().getBoolean("resolve_area", false);
        if (base == null || endpoint == null || payload == null) return Result.failure();
        try {
            String root = base.trim().replaceAll("/+$", "");
            JSONObject body = new JSONObject(payload);
            if (resolveArea) {
                String area = body.optString("area_name", "");
                JSONObject resolved = request(root + "/api/v1/areas/resolve?q=" + Uri.encode(area), null);
                body.put("area_name", resolved.optString("name", area));
                body.put("lat", resolved.getDouble("lat"));
                body.put("lon", resolved.getDouble("lon"));
            }
            int code = post(root + "/api/v1/" + endpoint, body);
            if ((code >= 200 && code < 300) || code == 409) return Result.success();
            if (code == 408 || code == 429 || code >= 500) return Result.retry();
            return Result.failure();
        } catch (HttpStatusException error) {
            if (error.code == 408 || error.code == 429 || error.code >= 500) return Result.retry();
            return Result.failure();
        } catch (java.io.IOException error) {
            return Result.retry();
        } catch (Exception error) {
            return Result.failure();
        }
    }

    private JSONObject request(String address, JSONObject body) throws Exception {
        HttpURLConnection connection = open(address, body != null);
        if (body != null) writeBody(connection, body);
        return readResponse(connection);
    }

    private int post(String address, JSONObject body) throws Exception {
        HttpURLConnection connection = open(address, true);
        connection.setRequestProperty("X-Client-Platform", "android");
        writeBody(connection, body);
        int code = connection.getResponseCode();
        closeResponse(connection, code);
        return code;
    }

    private HttpURLConnection open(String address, boolean hasBody) throws Exception {
        HttpURLConnection connection = (HttpURLConnection) new URL(address).openConnection();
        connection.setConnectTimeout(12000);
        connection.setReadTimeout(15000);
        connection.setRequestProperty("Accept", "application/json");
        if (hasBody) {
            connection.setRequestMethod("POST");
            connection.setDoOutput(true);
            connection.setRequestProperty("Content-Type", "application/json; charset=utf-8");
        }
        return connection;
    }

    private void writeBody(HttpURLConnection connection, JSONObject body) throws Exception {
        try (OutputStream output = connection.getOutputStream()) {
            output.write(body.toString().getBytes(StandardCharsets.UTF_8));
        }
    }

    private JSONObject readResponse(HttpURLConnection connection) throws Exception {
        int code = connection.getResponseCode();
        InputStream input = code >= 400 ? connection.getErrorStream() : connection.getInputStream();
        String text = read(input);
        connection.disconnect();
        if (code < 200 || code >= 300) throw new HttpStatusException(code);
        return new JSONObject(text.isEmpty() ? "{}" : text);
    }

    private void closeResponse(HttpURLConnection connection, int code) throws Exception {
        InputStream input = code >= 400 ? connection.getErrorStream() : connection.getInputStream();
        read(input);
        connection.disconnect();
    }

    private String read(InputStream input) throws Exception {
        if (input == null) return "";
        try (InputStream source = input; ByteArrayOutputStream output = new ByteArrayOutputStream()) {
            byte[] buffer = new byte[4096];
            int count;
            while ((count = source.read(buffer)) != -1) output.write(buffer, 0, count);
            return output.toString(StandardCharsets.UTF_8.name());
        }
    }

    private static final class HttpStatusException extends Exception {
        final int code;

        HttpStatusException(int code) {
            this.code = code;
        }
    }
}
