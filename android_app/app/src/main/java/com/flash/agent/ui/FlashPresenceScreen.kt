package com.flash.agent.ui

import android.speech.tts.TextToSpeech
import androidx.compose.foundation.background
import androidx.compose.foundation.border
import androidx.compose.foundation.layout.*
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.verticalScroll
import androidx.compose.material3.*
import androidx.compose.runtime.*
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import com.flash.agent.data.FlashApiClient
import com.flash.agent.data.PresenceSnapshotDto
import kotlinx.coroutines.launch
import java.util.Locale

data class SessionLogItem(
    val title: String,
    val status: String,
    val detail: String
)

@Composable
fun FlashPresenceScreen(
    apiClient: FlashApiClient = remember { FlashApiClient() }
) {
    val context = LocalContext.current
    val scope = rememberCoroutineScope()
    val scrollState = rememberScrollState()

    var serverUrl by remember { mutableStateOf(apiClient.baseUrl) }
    var accountId by remember { mutableStateOf("acc_android_01") }
    var secret by remember { mutableStateOf("flash_secret_2026") }
    var language by remember { mutableStateOf("pt") }
    var goalTitle by remember { mutableStateOf("Assistência Executiva") }
    var goalText by remember { mutableStateOf("") }
    var replyText by remember { mutableStateOf("Pronto para receber seu objetivo.") }
    var activePlanId by remember { mutableStateOf<String?>(null) }
    var activePlanStatus by remember { mutableStateOf("aguardando") }
    var voiceEnabled by remember { mutableStateOf(true) }
    var presence by remember { mutableStateOf(PresenceSnapshotDto(account_id = "acc_android_01")) }
    var errorMsg by remember { mutableStateOf<String?>(null) }
    var history by remember { mutableStateOf(listOf<SessionLogItem>()) }

    var tts by remember { mutableStateOf<TextToSpeech?>(null) }
    DisposableEffect(context) {
        val engine = TextToSpeech(context) { }
        tts = engine
        onDispose {
            engine.stop()
            engine.shutdown()
        }
    }

    fun speakOut(text: String, langCode: String) {
        if (!voiceEnabled || text.isBlank()) return
        val locale = when (langCode) {
            "en" -> Locale.US
            "fr" -> Locale.FRANCE
            else -> Locale("pt", "PT")
        }
        tts?.language = locale
        tts?.speak(text.take(300), TextToSpeech.QUEUE_FLUSH, null, "flash_utterance")
    }

    fun addLog(title: String, status: String, detail: String) {
        history = (listOf(SessionLogItem(title, status, detail)) + history).take(10)
    }

    val stateColor = when (presence.avatar_mode) {
        "LISTENING" -> Color(0xFF38BDF8)
        "THINKING" -> Color(0xFFA78BFA)
        "SPEAKING" -> Color(0xFFFACC15)
        else -> Color(0xFF22C55E)
    }

    Column(
        modifier = Modifier
            .fillMaxSize()
            .background(Color(0xFF070B14))
            .verticalScroll(scrollState)
            .padding(16.dp),
        verticalArrangement = Arrangement.spacedBy(14.dp)
    ) {
        Row(
            modifier = Modifier.fillMaxWidth(),
            horizontalArrangement = Arrangement.SpaceBetween,
            verticalAlignment = Alignment.CenterVertically
        ) {
            Column {
                Text(
                    text = "FLASH",
                    color = Color(0xFF38BDF8),
                    fontSize = 24.sp,
                    fontWeight = FontWeight.ExtraBold
                )
                Text(
                    text = "Workspace Autônomo • Cloud & Mobile",
                    color = Color(0xFF94A3B8),
                    fontSize = 12.sp
                )
            }
            Surface(
                color = Color(0xFF141F36),
                shape = RoundedCornerShape(999.dp)
            ) {
                Text(
                    text = "Plano: ${presence.plan_code}",
                    color = Color(0xFFE2E8F0),
                    fontSize = 12.sp,
                    modifier = Modifier.padding(horizontal = 12.dp, vertical = 6.dp)
                )
            }
        }

        // Card de Presença do Agente
        Row(
            verticalAlignment = Alignment.CenterVertically,
            horizontalArrangement = Arrangement.spacedBy(14.dp),
            modifier = Modifier
                .fillMaxWidth()
                .background(Color(0xFF0E1525), RoundedCornerShape(16.dp))
                .border(1.dp, stateColor.copy(alpha = 0.55f), RoundedCornerShape(16.dp))
                .padding(14.dp)
        ) {
            Box(
                contentAlignment = Alignment.Center,
                modifier = Modifier
                    .size(58.dp)
                    .background(stateColor.copy(alpha = 0.16f), CircleShape)
                    .border(2.dp, stateColor, CircleShape)
            ) {
                Text("FLASH", color = Color.White, fontSize = 11.sp, fontWeight = FontWeight.Bold)
            }
            Column(modifier = Modifier.weight(1f)) {
                Text("Estado: ${presence.avatar_mode}", color = stateColor, fontWeight = FontWeight.Bold, fontSize = 14.sp)
                Text(
                    "Idioma: ${presence.active_language.uppercase()} • Plano ativo: ${activePlanId ?: "nenhum"}",
                    color = Color(0xFFE2E8F0),
                    fontSize = 12.sp
                )
                Text(
                    "Memórias: ${presence.memory_entries} • Evoluções: ${presence.evolution_entries}",
                    color = Color(0xFF94A3B8),
                    fontSize = 11.sp
                )
            }
        }

        // Card de Conexão e Conta
        Column(
            verticalArrangement = Arrangement.spacedBy(10.dp),
            modifier = Modifier
                .fillMaxWidth()
                .background(Color(0xFF0E1525), RoundedCornerShape(16.dp))
                .border(1.dp, Color(0xFF223254), RoundedCornerShape(16.dp))
                .padding(14.dp)
        ) {
            Text("Servidor & Conta", color = Color.White, fontWeight = FontWeight.Bold, fontSize = 15.sp)

            OutlinedTextField(
                value = serverUrl,
                onValueChange = {
                    serverUrl = it
                    apiClient.baseUrl = it
                },
                label = { Text("URL da Nuvem / Servidor") },
                singleLine = true,
                modifier = Modifier.fillMaxWidth()
            )

            OutlinedTextField(
                value = accountId,
                onValueChange = { accountId = it },
                label = { Text("ID da Conta") },
                singleLine = true,
                modifier = Modifier.fillMaxWidth()
            )

            Row(horizontalArrangement = Arrangement.spacedBy(8.dp), modifier = Modifier.fillMaxWidth()) {
                listOf("pt", "kea", "fr", "en").forEach { langCode ->
                    FilterChip(
                        selected = language == langCode,
                        onClick = { language = langCode },
                        label = { Text(langCode.uppercase()) }
                    )
                }
            }

            Button(
                onClick = {
                    errorMsg = null
                    apiClient.baseUrl = serverUrl
                    presence = presence.copy(avatar_mode = "THINKING")
                    scope.launch {
                        runCatching {
                            apiClient.registerAndUpgradeCreator(accountId.trim(), secret, language)
                        }.onSuccess {
                            presence = it
                            val msg = "Conta ativa no plano ${it.plan_code} (${it.active_language.uppercase()})."
                            replyText = msg
                            addLog("Conta ativada", it.plan_code, msg)
                            speakOut(msg, language)
                        }.onFailure {
                            errorMsg = it.message
                            presence = presence.copy(avatar_mode = "READY")
                        }
                    }
                },
                modifier = Modifier.fillMaxWidth(),
                colors = ButtonDefaults.buttonColors(containerColor = Color(0xFF1E293B))
            ) {
                Text("Conectar / Ativar FLASH Creator", color = Color.White)
            }
        }

        // Card de Objetivo & Aprovação
        Column(
            verticalArrangement = Arrangement.spacedBy(10.dp),
            modifier = Modifier
                .fillMaxWidth()
                .background(Color(0xFF0E1525), RoundedCornerShape(16.dp))
                .border(1.dp, Color(0xFF223254), RoundedCornerShape(16.dp))
                .padding(14.dp)
        ) {
            Row(
                modifier = Modifier.fillMaxWidth(),
                horizontalArrangement = Arrangement.SpaceBetween,
                verticalAlignment = Alignment.CenterVertically
            ) {
                Text("Executar Objetivo", color = Color.White, fontWeight = FontWeight.Bold, fontSize = 15.sp)
                Row(verticalAlignment = Alignment.CenterVertically) {
                    Text("Voz", color = Color(0xFF94A3B8), fontSize = 12.sp)
                    Spacer(Modifier.width(6.dp))
                    Switch(checked = voiceEnabled, onCheckedChange = { voiceEnabled = it })
                }
            }

            OutlinedTextField(
                value = goalTitle,
                onValueChange = { goalTitle = it },
                label = { Text("Título / Contexto") },
                singleLine = true,
                modifier = Modifier.fillMaxWidth()
            )

            OutlinedTextField(
                value = goalText,
                onValueChange = { goalText = it },
                label = { Text("O que o FLASH deve fazer?") },
                minLines = 3,
                modifier = Modifier.fillMaxWidth()
            )

            Row(horizontalArrangement = Arrangement.spacedBy(10.dp), modifier = Modifier.fillMaxWidth()) {
                Button(
                    onClick = {
                        if (goalText.isBlank()) {
                            errorMsg = "Descreva seu objetivo antes de executar."
                            return@Button
                        }
                        errorMsg = null
                        apiClient.baseUrl = serverUrl
                        presence = presence.copy(avatar_mode = "THINKING")
                        scope.launch {
                            runCatching {
                                apiClient.dispatchGoal(
                                    accountId = accountId.trim(),
                                    secret = secret,
                                    goalTitle = goalTitle.ifBlank { "Objetivo" },
                                    modality = "text",
                                    content = goalText.trim(),
                                    language = language
                                )
                            }.onSuccess { res ->
                                presence = res.presence.copy(avatar_mode = "SPEAKING")
                                activePlanId = res.plan_id.ifBlank { activePlanId }
                                activePlanStatus = res.plan_status.ifBlank { "processado" }
                                replyText = res.reply_text
                                addLog(goalTitle, activePlanStatus, res.reply_text)
                                speakOut(res.reply_text, res.language)
                            }.onFailure {
                                errorMsg = it.message
                                presence = presence.copy(avatar_mode = "READY")
                            }
                        }
                    },
                    modifier = Modifier.weight(1f),
                    colors = ButtonDefaults.buttonColors(containerColor = Color(0xFF38BDF8))
                ) {
                    Text("Executar", color = Color(0xFF041220), fontWeight = FontWeight.Bold)
                }

                Button(
                    onClick = {
                        errorMsg = null
                        apiClient.baseUrl = serverUrl
                        presence = presence.copy(avatar_mode = "THINKING")
                        scope.launch {
                            runCatching {
                                apiClient.approveProposal(
                                    accountId = accountId.trim(),
                                    secret = secret,
                                    planId = activePlanId
                                )
                            }.onSuccess { res ->
                                presence = res.presence.copy(avatar_mode = "READY")
                                activePlanId = res.plan_id.ifBlank { activePlanId }
                                activePlanStatus = res.plan_status.ifBlank { "approved" }
                                replyText = res.reply_text
                                addLog("Confirmação (Aprovo)", activePlanStatus, res.reply_text)
                                speakOut(res.reply_text, language)
                            }.onFailure {
                                errorMsg = it.message
                                presence = presence.copy(avatar_mode = "READY")
                            }
                        }
                    },
                    modifier = Modifier.weight(1f),
                    colors = ButtonDefaults.buttonColors(containerColor = Color(0xFF22C55E))
                ) {
                    Text("Aprovo", color = Color(0xFF052010), fontWeight = FontWeight.ExtraBold)
                }
            }
        }

        if (errorMsg != null) {
            Surface(
                color = Color(0xFF3B1219),
                shape = RoundedCornerShape(12.dp),
                modifier = Modifier.fillMaxWidth()
            ) {
                Text(
                    text = errorMsg.orEmpty(),
                    color = Color(0xFFFCA5A5),
                    fontSize = 13.sp,
                    modifier = Modifier.padding(12.dp)
                )
            }
        }

        // Card de Resposta Atual
        Column(
            verticalArrangement = Arrangement.spacedBy(8.dp),
            modifier = Modifier
                .fillMaxWidth()
                .background(Color(0xFF0E1525), RoundedCornerShape(16.dp))
                .border(1.dp, Color(0xFF223254), RoundedCornerShape(16.dp))
                .padding(14.dp)
        ) {
            Row(
                modifier = Modifier.fillMaxWidth(),
                horizontalArrangement = Arrangement.SpaceBetween,
                verticalAlignment = Alignment.CenterVertically
            ) {
                Text("Resposta do FLASH", color = Color.White, fontWeight = FontWeight.Bold, fontSize = 15.sp)
                Text(activePlanStatus, color = Color(0xFF38BDF8), fontSize = 12.sp)
            }
            Text(
                text = replyText,
                color = Color(0xFFE2E8F0),
                fontSize = 14.sp,
                lineHeight = 20.sp
            )
        }

        // Histórico da Sessão
        if (history.isNotEmpty()) {
            Column(
                verticalArrangement = Arrangement.spacedBy(8.dp),
                modifier = Modifier
                    .fillMaxWidth()
                    .background(Color(0xFF0E1525), RoundedCornerShape(16.dp))
                    .border(1.dp, Color(0xFF223254), RoundedCornerShape(16.dp))
                    .padding(14.dp)
            ) {
                Text("Histórico da Sessão (${history.size})", color = Color.White, fontWeight = FontWeight.Bold, fontSize = 14.sp)
                history.forEach { item ->
                    Column(
                        modifier = Modifier
                            .fillMaxWidth()
                            .background(Color(0xFF080D18), RoundedCornerShape(10.dp))
                            .padding(10.dp)
                    ) {
                        Row(
                            modifier = Modifier.fillMaxWidth(),
                            horizontalArrangement = Arrangement.SpaceBetween
                        ) {
                            Text(item.title, color = Color(0xFF38BDF8), fontWeight = FontWeight.SemiBold, fontSize = 12.sp)
                            Text(item.status, color = Color(0xFF94A3B8), fontSize = 11.sp)
                        }
                        Spacer(Modifier.height(4.dp))
                        Text(item.detail, color = Color(0xFFE2E8F0), fontSize = 13.sp)
                    }
                }
            }
        }
    }
}
