package com.flash.agent.data

import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.withContext
import org.json.JSONObject
import java.io.BufferedReader
import java.io.InputStreamReader
import java.io.OutputStreamWriter
import java.net.HttpURLConnection
import java.net.URL

class FlashApiClient(
    var baseUrl: String = "http://127.0.0.1:8000"
) {
    private fun normalizedBaseUrl(): String = baseUrl.trim().trimEnd('/')

    suspend fun registerAndUpgradeCreator(
        accountId: String,
        secret: String,
        language: String
    ): PresenceSnapshotDto = withContext(Dispatchers.IO) {
        val regBody = JSONObject().apply {
            put("account_id", accountId)
            put("display_name", accountId)
            put("access_secret", secret)
            put("plan_code", "flash_creator")
            put("preferred_language", language)
        }.toString()

        postJson("/v1/accounts/register", regBody, ignoreConflict = true)

        val upBody = JSONObject().apply {
            put("account_id", accountId)
            put("access_secret", secret)
            put("new_plan_code", "flash_creator")
        }.toString()

        val upJson = JSONObject(postJson("/v1/accounts/upgrade", upBody))
        parsePresence(upJson.optJSONObject("presence"))
    }

    suspend fun dispatchGoal(
        accountId: String,
        secret: String,
        goalTitle: String,
        modality: String,
        content: String,
        language: String
    ): DispatchResponseDto = withContext(Dispatchers.IO) {
        val body = JSONObject().apply {
            put("account_id", accountId)
            put("access_secret", secret)
            put("goal_title", goalTitle)
            put("modality", modality)
            put("content", content)
            put("language", language)
        }.toString()

        val raw = postJson("/v1/dispatch", body)
        val json = JSONObject(raw)
        val modelText = json.optJSONObject("model_info")?.optString("response_text", "").orEmpty()
        val voiceText = json.optJSONObject("voice")?.optString("spoken_text", "").orEmpty()
        val reply = modelText.ifBlank { voiceText.ifBlank { "Objetivo verificado (${json.optString("plan_status")})." } }

        DispatchResponseDto(
            account_id = json.optString("account_id"),
            plan_id = json.optString("plan_id"),
            plan_status = json.optString("plan_status"),
            language = json.optString("language", language),
            reply_text = reply,
            presence = parsePresence(json.optJSONObject("presence"))
        )
    }

    suspend fun approveProposal(
        accountId: String,
        secret: String,
        planId: String? = null
    ): DispatchResponseDto = withContext(Dispatchers.IO) {
        val body = JSONObject().apply {
            put("account_id", accountId)
            put("access_secret", secret)
            if (!planId.isNullOrBlank()) {
                put("plan_id", planId)
            }
        }.toString()

        val raw = postJson("/v1/proposals/approve", body)
        val json = JSONObject(raw)
        val msg = json.optString("message", "").ifBlank {
            json.optString("audit_note", "Aprovação registrada (${json.optString("plan_status", "approved")}).")
        }

        DispatchResponseDto(
            account_id = json.optString("account_id", accountId),
            plan_id = json.optString("plan_id", planId.orEmpty()),
            plan_status = json.optString("plan_status", "approved"),
            language = json.optString("language", "pt"),
            reply_text = msg,
            presence = parsePresence(json.optJSONObject("presence"))
        )
    }

    suspend fun fetchPresence(accountId: String): PresenceSnapshotDto = withContext(Dispatchers.IO) {
        val url = URL("${normalizedBaseUrl()}/v1/presence/$accountId")
        val conn = (url.openConnection() as HttpURLConnection).apply {
            requestMethod = "GET"
            connectTimeout = 8000
            readTimeout = 8000
        }
        try {
            val code = conn.responseCode
            val stream = if (code in 200..299) conn.inputStream else conn.errorStream
            val text = BufferedReader(InputStreamReader(stream)).use { it.readText() }
            if (code !in 200..299) {
                throw IllegalStateException("Erro HTTP $code:$text")
            }
            parsePresence(JSONObject(text))
        } finally {
            conn.disconnect()
        }
    }

    private fun parsePresence(obj: JSONObject?): PresenceSnapshotDto {
        if (obj == null) return PresenceSnapshotDto()
        return PresenceSnapshotDto(
            account_id = obj.optString("account_id"),
            avatar_mode = obj.optString("avatar_mode", "READY"),
            active_language = obj.optString("active_language", "pt"),
            plan_code = obj.optString("plan_code", "starter"),
            creator_edition = obj.optBoolean("creator_edition", false),
            active_plan_id = if (obj.isNull("active_plan_id")) null else obj.optString("active_plan_id"),
            completed_steps = obj.optInt("completed_steps", 0),
            total_steps = obj.optInt("total_steps", 0),
            memory_entries = obj.optInt("memory_entries", 0),
            evolution_entries = obj.optInt("evolution_entries", 0),
            android_native_ready = obj.optBoolean("android_native_ready", true)
        )
    }

    private fun postJson(path: String, jsonBody: String, ignoreConflict: Boolean = false): String {
        val url = URL("${normalizedBaseUrl()}$path")
        val conn = (url.openConnection() as HttpURLConnection).apply {
            requestMethod = "POST"
            doOutput = true
            connectTimeout = 10000
            readTimeout = 25000
            setRequestProperty("Content-Type", "application/json; charset=UTF-8")
        }
        try {
            OutputStreamWriter(conn.outputStream, Charsets.UTF_8).use { writer ->
                writer.write(jsonBody)
            }
            val code = conn.responseCode
            val stream = if (code in 200..299) conn.inputStream else conn.errorStream
            val text = BufferedReader(InputStreamReader(stream)).use { it.readText() }
            if (code !in 200..299 && !(ignoreConflict && code == 409)) {
                throw IllegalStateException("Erro HTTP $code:$text")
            }
            return text
        } finally {
            conn.disconnect()
        }
    }
}
