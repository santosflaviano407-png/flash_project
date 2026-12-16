package com.flash.client.network

import okhttp3.OkHttpClient
import okhttp3.logging.HttpLoggingInterceptor
import retrofit2.Retrofit
import retrofit2.converter.gson.GsonConverterFactory
import retrofit2.http.Body
import retrofit2.http.GET
import retrofit2.http.POST
import retrofit2.http.Path
import java.util.concurrent.TimeUnit

data class DispatchRequest(
    val account_id: String,
    val access_secret: String,
    val goal_title: String,
    val modality: String = "text",
    val content: String,
    val language: String? = "pt"
)

data class DispatchResponse(
    val account_id: String? = null,
    val plan_id: String? = null,
    val plan_status: String? = null,
    val language: String? = null,
    val artifact_id: String? = null
)

data class ApproveProposalRequest(
    val account_id: String,
    val access_secret: String,
    val proposal_id: String? = null
)

interface FlashApiService {
    @GET("/v1/health")
    suspend fun health(): Map<String, Any>

    @POST("/v1/dispatch")
    suspend fun dispatch(@Body body: DispatchRequest): DispatchResponse

    @POST("/v1/proposals/approve")
    suspend fun approveProposal(@Body body: ApproveProposalRequest): Map<String, Any>

    @GET("/v1/commercial/{accountId}/status")
    suspend fun commercialStatus(@Path("accountId") accountId: String): Map<String, Any>
}

object FlashClient {
    fun create(baseUrl: String, enableLogs: Boolean = false): FlashApiService {
        val builder = OkHttpClient.Builder()
            .connectTimeout(15, TimeUnit.SECONDS)
            .readTimeout(45, TimeUnit.SECONDS)
            .writeTimeout(30, TimeUnit.SECONDS)

        if (enableLogs) {
            val log = HttpLoggingInterceptor().apply {
                level = HttpLoggingInterceptor.Level.BODY
            }
            builder.addInterceptor(log)
        }

        val normalizedUrl = if (baseUrl.endsWith("/")) baseUrl else "$baseUrl/"
        return Retrofit.Builder()
            .baseUrl(normalizedUrl)
            .client(builder.build())
            .addConverterFactory(GsonConverterFactory.create())
            .build()
            .create(FlashApiService::class.java)
    }
}
