package com.flash.client.ui

import android.content.Context
import android.speech.tts.TextToSpeech
import com.flash.client.network.ApproveProposalRequest
import com.flash.client.network.DispatchRequest
import com.flash.client.network.FlashApiService
import java.util.Locale

data class FlashUiState(
    val isLoading: Boolean = false,
    val statusMessage: String = "Pronto",
    val lastPlanId: String? = null,
    val lastProposalId: String? = null,
    val errorMessage: String? = null
)

class FlashController(
    private val api: FlashApiService,
    context: Context
) {
    private var ttsReady = false
    private val tts: TextToSpeech = TextToSpeech(context.applicationContext) { status ->
        ttsReady = status == TextToSpeech.SUCCESS
        if (ttsReady) {
            tts.language = Locale("pt", "PT")
        }
    }

    fun speak(text: String, lang: String = "pt") {
        if (!ttsReady || text.isBlank()) return
        tts.language = when (lang.lowercase()) {
            "en" -> Locale.US
            "fr" -> Locale.FRANCE
            else -> Locale("pt", "PT")
        }
        tts.speak(text, TextToSpeech.QUEUE_FLUSH, null, "flash_utterance")
    }

    suspend fun sendGoal(
        accountId: String,
        accessSecret: String,
        goalTitle: String,
        content: String,
        language: String = "pt",
        speakResult: Boolean = true
    ): FlashUiState {
        return try {
            val res = api.dispatch(
                DispatchRequest(
                    account_id = accountId,
                    access_secret = accessSecret,
                    goal_title = goalTitle,
                    modality = if (speakResult) "audio" else "text",
                    content = content,
                    language = language
                )
            )
            val msg = "Plano ${res.plan_id ?: ""} concluído (${res.plan_status ?: "ok"})"
            if (speakResult) speak(msg, res.language ?: language)
            FlashUiState(
                isLoading = false,
                statusMessage = msg,
                lastPlanId = res.plan_id,
                errorMessage = null
            )
        } catch (e: Exception) {
            FlashUiState(
                isLoading = false,
                statusMessage = "Falha ao despachar",
                errorMessage = e.message ?: "Erro de rede"
            )
        }
    }

    suspend fun onApproveClicked(
        accountId: String,
        accessSecret: String,
        proposalId: String?
    ): FlashUiState {
        return try {
            api.approveProposal(
                ApproveProposalRequest(
                    account_id = accountId,
                    access_secret = accessSecret,
                    proposal_id = proposalId
                )
            )
            val msg = "Proposta aprovada e executada"
            speak(msg, "pt")
            FlashUiState(
                isLoading = false,
                statusMessage = msg,
                lastProposalId = proposalId,
                errorMessage = null
            )
        } catch (e: Exception) {
            FlashUiState(
                isLoading = false,
                statusMessage = "Falha ao aprovar",
                errorMessage = e.message ?: "Erro de rede"
            )
        }
    }

    fun release() {
        tts.stop()
        tts.shutdown()
    }
}
