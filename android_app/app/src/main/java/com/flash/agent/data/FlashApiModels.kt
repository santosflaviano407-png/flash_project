package com.flash.agent.data

data class PresenceSnapshotDto(
    val account_id: String = "",
    val avatar_mode: String = "READY", // READY | LISTENING | THINKING | SPEAKING
    val active_language: String = "pt",
    val plan_code: String = "starter",
    val creator_edition: Boolean = false,
    val active_plan_id: String? = null,
    val completed_steps: Int = 0,
    val total_steps: Int = 0,
    val memory_entries: Int = 0,
    val evolution_entries: Int = 0,
    val android_native_ready: Boolean = true
)

data class DispatchResponseDto(
    val account_id: String = "",
    val plan_id: String = "",
    val plan_status: String = "",
    val language: String = "pt",
    val reply_text: String = "",
    val presence: PresenceSnapshotDto = PresenceSnapshotDto()
)
