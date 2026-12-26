package com.drnai.app

import android.os.Bundle
import android.content.Intent
import android.net.Uri
import android.util.Base64
import android.provider.OpenableColumns
import androidx.activity.ComponentActivity
import androidx.activity.compose.rememberLauncherForActivityResult
import androidx.activity.result.contract.ActivityResultContracts
import androidx.activity.compose.setContent
import androidx.compose.foundation.background
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.verticalScroll
import androidx.compose.foundation.layout.*
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.items
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.text.KeyboardOptions
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.filled.AccountBalanceWallet
import androidx.compose.material.icons.filled.Chat
import androidx.compose.material.icons.filled.Refresh
import androidx.compose.material.icons.filled.SupportAgent
import coil.compose.AsyncImage
import androidx.compose.material3.*
import androidx.compose.runtime.*
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.style.TextAlign
import androidx.compose.ui.text.input.KeyboardType
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import androidx.compose.ui.unit.IntOffset
import androidx.compose.ui.unit.IntRect
import androidx.compose.ui.unit.IntSize
import androidx.compose.ui.unit.LayoutDirection
import androidx.compose.ui.window.Popup
import androidx.compose.ui.window.PopupPositionProvider
import androidx.compose.ui.window.PopupProperties
import androidx.security.crypto.EncryptedSharedPreferences
import androidx.security.crypto.MasterKey
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.launch
import kotlinx.coroutines.withContext
import okhttp3.MediaType.Companion.toMediaType
import okhttp3.OkHttpClient
import okhttp3.Request
import okhttp3.RequestBody.Companion.toRequestBody
import org.json.JSONObject
import org.json.JSONArray
import java.io.IOException
import java.util.concurrent.TimeUnit

private const val BASE_URL = "http://127.0.0.1:8765"
private val http = OkHttpClient.Builder()
    .connectTimeout(4, TimeUnit.SECONDS)
    .readTimeout(90, TimeUnit.SECONDS)
    .build()

class MainActivity : ComponentActivity() {
    private val prefs by lazy {
        val key = MasterKey.Builder(this).setKeyScheme(MasterKey.KeyScheme.AES256_GCM).build()
        EncryptedSharedPreferences.create(
            this, "drn_secure_session", key,
            EncryptedSharedPreferences.PrefKeyEncryptionScheme.AES256_SIV,
            EncryptedSharedPreferences.PrefValueEncryptionScheme.AES256_GCM
        )
    }
    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        setContent {
            DrnTheme {
                DrnApp(
                    getToken = { prefs.getString("token", null) },
                    saveToken = { prefs.edit().putString("token", it).apply() },
                    clearToken = { prefs.edit().remove("token").apply() }
                )
            }
        }
    }
}

@Composable
private fun DrnTheme(content: @Composable () -> Unit) {
    val bg = Color(0xFF0B1020)
    val panel = Color(0xFF151D32)
    MaterialTheme(
        colorScheme = darkColorScheme(
            primary = Color(0xFF8B7CFF),
            secondary = Color(0xFF41D6C3),
            background = bg,
            surface = panel,
            onBackground = Color(0xFFF2F4FF),
            onSurface = Color(0xFFF2F4FF)
        ),
        content = content
    )
}

private data class ChatLine(val role: String, val content: String)

@OptIn(ExperimentalMaterial3Api::class)
@Composable
private fun DrnApp(getToken: () -> String?, saveToken: (String) -> Unit, clearToken: () -> Unit) {
    var token by remember { mutableStateOf(getToken()) }
    var pairingCode by remember { mutableStateOf("") }
    var userId by remember { mutableStateOf("") }
    var balance by remember { mutableStateOf("—") }
    var model by remember { mutableStateOf("—") }
    var activeModelId by remember { mutableStateOf("") }
    var activeModelProvider by remember { mutableStateOf("inferway") }
    var modelSelectable by remember { mutableStateOf(false) }
    var modelMenuExpanded by remember { mutableStateOf(false) }
    var selectedCatalogProvider by remember { mutableStateOf("inferway") }
    var modelCatalog by remember { mutableStateOf<JSONArray?>(null) }
    var imagePrompt by remember { mutableStateOf("") }
    var imageUrl by remember { mutableStateOf("") }
    var selectedPackage by remember { mutableIntStateOf(100) }
    var invoiceId by remember { mutableStateOf("") }
    var paymentUrl by remember { mutableStateOf("") }
    var invoiceInfo by remember { mutableStateOf("") }
    var showSupport by remember { mutableStateOf(false) }
    var supportSubject by remember { mutableStateOf("") }
    var supportMessage by remember { mutableStateOf("") }
    var supportTickets by remember { mutableStateOf<JSONArray?>(null) }
    var conversationId by remember { mutableStateOf("default") }
    var conversations by remember { mutableStateOf<JSONArray?>(null) }
    var conversationMenu by remember { mutableStateOf(false) }
    var documentId by remember { mutableStateOf("") }
    var documentName by remember { mutableStateOf("") }
    var isAdmin by remember { mutableStateOf(false) }
    var adminSummary by remember { mutableStateOf<JSONObject?>(null) }
    val localContext = LocalContext.current
    var chatInput by remember { mutableStateOf("") }
    var status by remember { mutableStateOf("برای شروع، در تلگرام دستور /app_pair را ارسال کنید.") }
    var busy by remember { mutableStateOf(false) }
    var tab by remember { mutableStateOf("chat") }
    val lines = remember { mutableStateListOf<ChatLine>() }
    val scope = rememberCoroutineScope()

    suspend fun api(path: String, method: String = "GET", body: JSONObject? = null, auth: Boolean = true): JSONObject =
        withContext(Dispatchers.IO) {
            val builder = Request.Builder().url(BASE_URL + path)
            if (auth && token != null) builder.addHeader("Authorization", "Bearer $token")
            if (body != null) {
                builder.method(method, body.toString().toRequestBody("application/json".toMediaType()))
            } else if (method != "GET") builder.method(method, ByteArray(0).toRequestBody(null))
            val response = http.newCall(builder.build()).execute()
            val text = response.body?.string().orEmpty()
            if (!response.isSuccessful) {
                val detail = try { JSONObject(text).optString("detail", text) } catch (_: Exception) { text }
                throw IOException(detail.ifBlank { "HTTP ${response.code}" })
            }
            if (text.isBlank()) JSONObject() else JSONObject(text)
        }

    val documentPicker = rememberLauncherForActivityResult(ActivityResultContracts.OpenDocument()) { uri ->
        if (uri != null) {
            scope.launch {
                busy = true
                try {
                    val bytes = withContext(Dispatchers.IO) {
                        localContext.contentResolver.openInputStream(uri)?.use { it.readBytes() }
                            ?: throw IOException("خواندن فایل ممکن نشد.")
                    }
                    if (bytes.size > 8 * 1024 * 1024) throw IOException("حجم فایل بیش از ۸ مگابایت است.")
                    val name = localContext.contentResolver.query(uri, null, null, null, null)?.use { cursor ->
                        val index = cursor.getColumnIndex(OpenableColumns.DISPLAY_NAME)
                        if (cursor.moveToFirst() && index >= 0) cursor.getString(index) else null
                    } ?: "document.txt"
                    val result = api(
                        "/v1/documents", "POST",
                        JSONObject().put("filename", name).put("content_base64", Base64.encodeToString(bytes, Base64.NO_WRAP))
                    )
                    documentId = result.optString("document_id")
                    documentName = result.optString("filename", name)
                    status = "فایل $documentName آمادهٔ تحلیل است."
                } catch (e: Exception) { status = e.message ?: "بارگذاری فایل ناموفق بود." }
                busy = false
            }
        }
    }
    suspend fun refresh() {
        val me = api("/v1/me")
        userId = me.optString("user_id")
        isAdmin = me.optBoolean("is_admin", false)
        val w = api("/v1/wallet")
        balance = w.optString("balance", "—")
        val m = api("/v1/models")
        model = m.optString("model_label", m.optString("model_id", "—"))
        activeModelId = m.optString("model_id", "")
        activeModelProvider = m.optString("provider", "inferway")
        selectedCatalogProvider = activeModelProvider
        modelSelectable = m.optBoolean("selectable", false)
    }

    LaunchedEffect(token) {
        if (token != null) {
            try {
                refresh()
                conversations = api("/v1/conversations").optJSONArray("conversations")
                val history = api("/v1/history?conversation_id=$conversationId").optJSONArray("messages") ?: JSONArray()
                lines.clear()
                for (i in 0 until history.length()) {
                    val item = history.optJSONObject(i) ?: continue
                    lines.add(ChatLine(item.optString("role"), item.optString("content")))
                }
                status = "اتصال برقرار است."
            } catch (e: Exception) { status = e.message ?: "ارتباط با Backend برقرار نشد." }
        }
    }

    Surface(Modifier.fillMaxSize(), color = MaterialTheme.colorScheme.background) {
        Column(Modifier.fillMaxSize().padding(18.dp)) {
            Row(verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.SpaceBetween, modifier = Modifier.fillMaxWidth()) {
                Column {
                    Text("Drn AI", fontSize = 28.sp, fontWeight = FontWeight.Bold)
                    Text("Android • 4.2.1", color = Color(0xFF9BA7C4), fontSize = 12.sp)
                }
                AssistChip(onClick = {
                    scope.launch { busy = true; try { refresh(); status = "به‌روزرسانی شد." } catch(e: Exception) { status = e.message ?: "خطا" }; busy = false }
                }, label = { Text("تازه‌سازی") }, leadingIcon = { Icon(Icons.Default.Refresh, null) })
            }
            Spacer(Modifier.height(14.dp))
            if (token == null) {
                Card(colors = CardDefaults.cardColors(containerColor = MaterialTheme.colorScheme.surface), shape = RoundedCornerShape(22.dp)) {
                    Column(Modifier.padding(18.dp), verticalArrangement = Arrangement.spacedBy(12.dp)) {
                        Text("اتصال به حساب تلگرام", fontSize = 20.sp, fontWeight = FontWeight.SemiBold)
                        Text("در گفت‌وگوی ربات Drn AI دستور /app_pair را بفرستید و کد ۸ رقمی را اینجا وارد کنید.", color = Color(0xFFB7C2DA))
                        OutlinedTextField(
                            value = pairingCode, onValueChange = { pairingCode = it.filter(Char::isDigit).take(8) },
                            label = { Text("کد اتصال ۸ رقمی") }, keyboardOptions = KeyboardOptions(keyboardType = KeyboardType.Number),
                            modifier = Modifier.fillMaxWidth(), singleLine = true
                        )
                        Button(
                            enabled = pairingCode.length == 8 && !busy,
                            onClick = {
                                scope.launch {
                                    busy = true
                                    try {
                                        val result = api("/v1/auth/pair", "POST", JSONObject().put("code", pairingCode), false)
                                        val newToken = result.getString("access_token")
                                        saveToken(newToken); token = newToken; pairingCode = ""
                                        status = "اتصال با موفقیت انجام شد."
                                    } catch (e: Exception) { status = e.message ?: "خطا در اتصال" }
                                    busy = false
                                }
                            }, modifier = Modifier.fillMaxWidth()
                        ) { Text(if (busy) "در حال اتصال..." else "اتصال حساب") }
                    }
                }
            } else {
                Row(horizontalArrangement = Arrangement.spacedBy(10.dp), modifier = Modifier.fillMaxWidth()) {
                    StatCard("موجودی کیف پول", "$balance توکن", Modifier.weight(1f), Icons.Default.AccountBalanceWallet)
                    StatCard("مدل فعال", model, Modifier.weight(1f), Icons.Default.Chat)
                }
                Spacer(Modifier.height(12.dp))
                val tabIndex = when (tab) { "chat" -> 0; "image" -> 1; "models" -> 2; "wallet" -> 3; else -> 4 }
                TabRow(selectedTabIndex = tabIndex, containerColor = Color.Transparent) {
                    Tab(selected = tab == "chat", onClick = { tab = "chat" }, text = { Text("چت") }, icon = { Icon(Icons.Default.Chat, null) })
                    Tab(selected = tab == "image", onClick = { tab = "image" }, text = { Text("تصویر") })
                    Tab(selected = tab == "models", onClick = { tab = "models" }, text = { Text("مدل‌ها") })
                    Tab(selected = tab == "wallet", onClick = { tab = "wallet" }, text = { Text("کیف پول") }, icon = { Icon(Icons.Default.AccountBalanceWallet, null) })
                    if (isAdmin) {
                        Tab(selected = tab == "admin", onClick = {
                            tab = "admin"
                            scope.launch {
                                busy = true
                                try { adminSummary = api("/v1/admin/overview"); status = "گزارش مدیریت به‌روز شد." }
                                catch (e: Exception) { status = e.message ?: "دریافت گزارش مدیریت ناموفق بود." }
                                busy = false
                            }
                        }, text = { Text("مدیریت") })
                    }
                }
                Spacer(Modifier.height(10.dp))
                if (tab == "chat") {
                    Row(Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.SpaceBetween, verticalAlignment = Alignment.CenterVertically) {
                        Box {
                            TextButton(onClick = {
                                scope.launch {
                                    try { conversations = api("/v1/conversations").optJSONArray("conversations"); conversationMenu = true }
                                    catch (e: Exception) { status = e.message ?: "دریافت گفت‌وگوها ناموفق بود." }
                                }
                            }) { Text("گفت‌وگوها ▾") }
                            DropdownMenu(expanded = conversationMenu, onDismissRequest = { conversationMenu = false }) {
                                val list = conversations
                                if (list != null) {
                                    for (i in 0 until list.length()) {
                                        val item = list.optJSONObject(i) ?: continue
                                        val id = item.optString("conversation_id")
                                        DropdownMenuItem(
                                            text = { Text(item.optString("title", id)) },
                                            onClick = {
                                                conversationMenu = false
                                                conversationId = id
                                                scope.launch {
                                                    busy = true
                                                    try {
                                                        val history = api("/v1/history?conversation_id=$id").optJSONArray("messages") ?: JSONArray()
                                                        lines.clear()
                                                        for (j in 0 until history.length()) {
                                                            val message = history.optJSONObject(j) ?: continue
                                                            lines.add(ChatLine(message.optString("role"), message.optString("content")))
                                                        }
                                                        status = "گفت‌وگو بارگذاری شد."
                                                    } catch (e: Exception) { status = e.message ?: "بارگذاری گفت‌وگو ناموفق بود." }
                                                    busy = false
                                                }
                                            }
                                        )
                                    }
                                }
                            }
                        }
                        TextButton(enabled = !busy, onClick = {
                            scope.launch {
                                busy = true
                                try {
                                    val result = api("/v1/conversations", "POST", JSONObject().put("title", "گفت‌وگوی جدید"))
                                    conversationId = result.optString("conversation_id", "default")
                                    lines.clear()
                                    conversations = api("/v1/conversations").optJSONArray("conversations")
                                    status = "گفت‌وگوی جدید ساخته شد."
                                } catch (e: Exception) { status = e.message ?: "ساخت گفت‌وگو ناموفق بود." }
                                busy = false
                            }
                        }) { Text("+ گفت‌وگوی جدید") }
                    }
                    LazyColumn(Modifier.weight(1f).fillMaxWidth(), verticalArrangement = Arrangement.spacedBy(8.dp)) {
                        items(lines) { line ->
                            val mine = line.role == "user"
                            Box(Modifier.fillMaxWidth(), contentAlignment = if (mine) Alignment.CenterEnd else Alignment.CenterStart) {
                                Card(
                                    modifier = Modifier.fillMaxWidth(0.92f),
                                    colors = CardDefaults.cardColors(containerColor = if (mine) Color(0xFF28385A) else MaterialTheme.colorScheme.surface),
                                    shape = RoundedCornerShape(16.dp)
                                ) { Text(line.content, Modifier.padding(12.dp), lineHeight = 22.sp) }
                            }
                        }
                    }
                    Row(
                        Modifier.fillMaxWidth(),
                        horizontalArrangement = Arrangement.spacedBy(8.dp),
                        verticalAlignment = Alignment.CenterVertically
                    ) {
                        Box {
                            OutlinedButton(
                                enabled = modelSelectable && !busy,
                                onClick = {
                                    scope.launch {
                                        busy = true
                                        try {
                                            modelCatalog = api("/v1/models?provider=$activeModelProvider")
                                                .optJSONArray("models") ?: JSONArray()
                                            modelMenuExpanded = true
                                        } catch (e: Exception) {
                                            status = e.message ?: "دریافت فهرست مدل‌ها ناموفق بود."
                                        }
                                        busy = false
                                    }
                                }
                            ) { Text("مدل: $model", maxLines = 1) }
                            if (modelMenuExpanded) {
                                Popup(
                                    popupPositionProvider = object : PopupPositionProvider {
                                        override fun calculatePosition(
                                            anchorBounds: IntRect,
                                            windowSize: IntSize,
                                            layoutDirection: LayoutDirection,
                                            popupContentSize: IntSize
                                        ): IntOffset {
                                            val preferredX = if (layoutDirection == LayoutDirection.Rtl) {
                                                anchorBounds.right - popupContentSize.width
                                            } else {
                                                anchorBounds.left
                                            }
                                            val maxX = (windowSize.width - popupContentSize.width).coerceAtLeast(0)
                                            val x = preferredX.coerceIn(0, maxX)
                                            val y = (anchorBounds.top - popupContentSize.height - 8).coerceAtLeast(0)
                                            return IntOffset(x, y)
                                        }
                                    },
                                    onDismissRequest = { modelMenuExpanded = false },
                                    properties = PopupProperties(focusable = true)
                                ) {
                                    Surface(
                                        modifier = Modifier
                                            .widthIn(min = 220.dp, max = 320.dp)
                                            .heightIn(max = 320.dp),
                                        shape = RoundedCornerShape(16.dp),
                                        color = MaterialTheme.colorScheme.surface,
                                        shadowElevation = 10.dp
                                    ) {
                                        Column(Modifier.verticalScroll(rememberScrollState())) {
                                            val catalog = modelCatalog
                                            if (catalog != null) {
                                                for (index in 0 until catalog.length()) {
                                                    val item = catalog.optJSONObject(index) ?: continue
                                                    val modelId = item.optString("id")
                                                    DropdownMenuItem(
                                                        text = {
                                                            Column {
                                                                Text(item.optString("label", modelId))
                                                                val modelStatus = item.optString("status")
                                                                if (modelStatus.isNotBlank()) {
                                                                    Text(modelStatus, color = Color(0xFF9BA7C4), fontSize = 11.sp)
                                                                }
                                                            }
                                                        },
                                                        onClick = {
                                                            modelMenuExpanded = false
                                                            scope.launch {
                                                                busy = true
                                                                try {
                                                                    val result = api(
                                                                        "/v1/models",
                                                                        "POST",
                                                                        JSONObject()
                                                                            .put("provider", activeModelProvider)
                                                                            .put("model", modelId)
                                                                    )
                                                                    activeModelId = result.optString("model_id", modelId)
                                                                    activeModelProvider = result.optString("provider", activeModelProvider)
                                                                    model = result.optString("model_label", modelId)
                                                                    modelSelectable = true
                                                                    status = "مدل فعال تغییر کرد."
                                                                } catch (e: Exception) {
                                                                    status = e.message ?: "تغییر مدل ناموفق بود."
                                                                }
                                                                busy = false
                                                            }
                                                        }
                                                    )
                                                }
                                            }
                                        }
                                    }
                                }
                            }
                        }
                        Spacer(Modifier.weight(1f))
                        TextButton(
                            enabled = !busy,
                            onClick = {
                                documentPicker.launch(
                                    arrayOf(
                                        "application/pdf",
                                        "text/plain",
                                        "text/markdown",
                                        "text/csv",
                                        "application/json"
                                    )
                                )
                            }
                        ) {
                            Text(if (documentName.isBlank()) "پیوست فایل" else "فایل: $documentName", maxLines = 1)
                        }
                        if (documentId.isNotBlank()) {
                            TextButton(
                                enabled = !busy,
                                onClick = {
                                    val id = documentId
                                    scope.launch {
                                        try { api("/v1/documents/$id", "DELETE") } catch (_: Exception) { }
                                        documentId = ""
                                        documentName = ""
                                    }
                                }
                            ) { Text("حذف") }
                        }
                    }
                    OutlinedTextField(
                        value = chatInput,
                        onValueChange = { chatInput = it },
                        modifier = Modifier.fillMaxWidth().heightIn(min = 104.dp),
                        placeholder = { Text("پیام وارد کنید") },
                        minLines = 2,
                        maxLines = 8,
                        textStyle = MaterialTheme.typography.bodyLarge.copy(textAlign = TextAlign.Left)
                    )
                    Button(
                        enabled = chatInput.isNotBlank() && !busy,
                        modifier = Modifier.fillMaxWidth(),
                        onClick = {
                            val msg = chatInput.trim()
                            chatInput = ""
                            lines.add(ChatLine("user", msg))
                            scope.launch {
                                busy = true
                                try {
                                    val requestBody = JSONObject().put("message", msg).put("conversation_id", conversationId)
                                    if (documentId.isNotBlank()) requestBody.put("document_id", documentId.toLong())
                                    val result = api("/v1/chat", "POST", requestBody)
                                    documentId = ""; documentName = ""
                                    lines.add(ChatLine("assistant", result.optString("answer")))
                                    balance = api("/v1/wallet").optString("balance", balance)
                                } catch (e: Exception) {
                                    lines.add(ChatLine("assistant", "⚠️ ${e.message ?: "خطا"}"))
                                }
                                busy = false
                            }
                        }
                    ) { Text(if (busy) "در حال پاسخ..." else "ارسال پیام") }
                } else if (tab == "admin" && isAdmin) {
                    Column(Modifier.weight(1f).fillMaxWidth(), verticalArrangement = Arrangement.spacedBy(8.dp)) {
                        Text("داشبورد مدیریت Drn AI", fontSize = 20.sp, fontWeight = FontWeight.Bold)
                        Button(enabled = !busy, onClick = {
                            scope.launch {
                                busy = true
                                try { adminSummary = api("/v1/admin/overview"); status = "گزارش به‌روز شد." }
                                catch (e: Exception) { status = e.message ?: "خطا" }
                                busy = false
                            }
                        }, modifier = Modifier.fillMaxWidth()) { Text("به‌روزرسانی آمار") }
                        val data = adminSummary
                        if (data != null) {
                            LazyColumn(Modifier.weight(1f), verticalArrangement = Arrangement.spacedBy(6.dp)) {
                                val metrics = listOf(
                                    "کل کاربران" to data.optString("users_total"),
                                    "فعال ۲۴ ساعت" to data.optString("active_24h"),
                                    "فعال ۷ روز" to data.optString("active_7d"),
                                    "کل درخواست‌ها" to data.optString("requests_total"),
                                    "درخواست ناموفق" to data.optString("requests_failed"),
                                    "پرداخت‌های در انتظار" to data.optString("payments_pending"),
                                    "واریزی تأییدشده (ریال)" to data.optString("approved_rial"),
                                    "تیکت‌های باز" to data.optString("support_open"),
                                    "میانگین بازخورد" to data.optString("feedback_average"),
                                    "سود ثبت‌شده (توکن)" to data.optString("profit_tokens"),
                                    "هزینه ثبت‌شده ارائه‌دهنده (تومان)" to data.optString("provider_cost_toman")
                                )
                                items(metrics) { metric ->
                                    Card(Modifier.fillMaxWidth(), colors = CardDefaults.cardColors(containerColor = MaterialTheme.colorScheme.surface)) {
                                        Row(Modifier.fillMaxWidth().padding(12.dp), horizontalArrangement = Arrangement.SpaceBetween) {
                                            Text(metric.first, color = Color(0xFFB7C2DA))
                                            Text(metric.second, fontWeight = FontWeight.Bold)
                                        }
                                    }
                                }
                            }
                        } else {
                            Text("برای مشاهده گزارش، دکمه به‌روزرسانی آمار را بزن.", color = Color(0xFFB7C2DA))
                        }
                    }
                } else if (tab == "models") {
                    Column(Modifier.weight(1f).fillMaxWidth(), verticalArrangement = Arrangement.spacedBy(10.dp)) {
                        Text("انتخاب مدل رایگان", fontSize = 20.sp, fontWeight = FontWeight.Bold)
                        Text("مدل‌های پولی را فعلاً از ربات تلگرام انتخاب کن.", color = Color(0xFFB7C2DA))
                        Row(horizontalArrangement = Arrangement.spacedBy(6.dp)) {
                            listOf("inferway" to "پیشنهادی", "apillmfree" to "رایگان ۱", "kitani" to "رایگان ۲").forEach { (provider, label) ->
                                FilterChip(selected = selectedCatalogProvider == provider, onClick = {
                                    selectedCatalogProvider = provider
                                    scope.launch {
                                        busy = true
                                        try { modelCatalog = api("/v1/models?provider=$provider").optJSONArray("models"); status = "فهرست مدل‌ها دریافت شد." }
                                        catch (e: Exception) { status = e.message ?: "دریافت مدل‌ها ناموفق بود." }
                                        busy = false
                                    }
                                }, label = { Text(label) })
                            }
                        }
                        Button(onClick = {
                            scope.launch {
                                busy = true
                                try { modelCatalog = api("/v1/models?provider=$selectedCatalogProvider").optJSONArray("models"); status = "فهرست مدل‌ها به‌روز شد." }
                                catch (e: Exception) { status = e.message ?: "خطا" }
                                busy = false
                            }
                        }, enabled = !busy, modifier = Modifier.fillMaxWidth()) { Text("دریافت فهرست مدل‌ها") }
                        LazyColumn(Modifier.weight(1f)) {
                            val items = modelCatalog
                            if (items != null) {
                                items(items.length()) { index ->
                                    val item = items.optJSONObject(index) ?: JSONObject()
                                    val modelId = item.optString("id")
                                    Card(Modifier.fillMaxWidth().padding(vertical = 3.dp), colors = CardDefaults.cardColors(containerColor = MaterialTheme.colorScheme.surface)) {
                                        Row(Modifier.fillMaxWidth().padding(10.dp), verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.SpaceBetween) {
                                            Column(Modifier.weight(1f)) {
                                                Text(item.optString("label", modelId), fontWeight = FontWeight.SemiBold)
                                                Text(item.optString("status"), color = Color(0xFF9BA7C4), fontSize = 11.sp)
                                            }
                                            TextButton(enabled = !busy, onClick = {
                                                scope.launch {
                                                    busy = true
                                                    try {
                                                        val result = api("/v1/models", "POST", JSONObject().put("provider", selectedCatalogProvider).put("model", modelId))
                                                        model = result.optString("model_label", modelId)
                                                        status = "مدل فعال تغییر کرد."
                                                    } catch (e: Exception) { status = e.message ?: "تغییر مدل ناموفق بود." }
                                                    busy = false
                                                }
                                            }) { Text("انتخاب") }
                                        }
                                    }
                                }
                            }
                        }
                    }
                } else if (tab == "image") {
                    Column(Modifier.weight(1f).fillMaxWidth(), verticalArrangement = Arrangement.spacedBy(10.dp)) {
                        Text("استودیو تصویر", fontSize = 20.sp, fontWeight = FontWeight.Bold)
                        OutlinedTextField(value = imagePrompt, onValueChange = { imagePrompt = it }, modifier = Modifier.fillMaxWidth(), label = { Text("توضیح تصویر") }, minLines = 2, maxLines = 4)
                        Button(enabled = imagePrompt.isNotBlank() && !busy, onClick = {
                            val prompt = imagePrompt.trim()
                            imagePrompt = ""
                            imageUrl = ""
                            scope.launch {
                                busy = true
                                try {
                                    val result = api("/v1/images", "POST", JSONObject().put("prompt", prompt))
                                    imageUrl = result.optString("image_url")
                                    status = if (result.optBoolean("pending")) "درخواست در صف است؛ شناسه: " + result.optString("job_id") else "تصویر آماده شد."
                                } catch (e: Exception) { status = e.message ?: "تولید تصویر ناموفق بود." }
                                busy = false
                            }
                        }, modifier = Modifier.fillMaxWidth()) { Text(if (busy) "در حال تولید..." else "تولید تصویر رایگان") }
                        if (imageUrl.isNotBlank()) {
                            AsyncImage(model = imageUrl, contentDescription = "Generated image", modifier = Modifier.fillMaxWidth().weight(1f))
                        }
                    }
                } else {
                    Card(colors = CardDefaults.cardColors(containerColor = MaterialTheme.colorScheme.surface), shape = RoundedCornerShape(20.dp)) {
                        Column(Modifier.padding(16.dp), verticalArrangement = Arrangement.spacedBy(10.dp)) {
                            Text("کیف پول Drn AI", fontSize = 20.sp, fontWeight = FontWeight.Bold)
                            Text("موجودی: $balance توکن")
                            Text("بستهٔ شارژ را انتخاب کن. تأیید پرداخت فقط از سمت درگاه انجام می‌شود.", color = Color(0xFFB7C2DA))
                            Row(horizontalArrangement = Arrangement.spacedBy(6.dp)) {
                                listOf(50, 100, 250).forEach { amount ->
                                    FilterChip(selected = selectedPackage == amount, onClick = { selectedPackage = amount }, label = { Text("$amount") })
                                }
                            }
                            Row(horizontalArrangement = Arrangement.spacedBy(6.dp)) {
                                listOf(500, 1000).forEach { amount ->
                                    FilterChip(selected = selectedPackage == amount, onClick = { selectedPackage = amount }, label = { Text("$amount") })
                                }
                            }
                            Button(enabled = !busy, onClick = {
                                scope.launch {
                                    busy = true
                                    try {
                                        val result = api("/v1/wallet/invoice/$selectedPackage", "POST", JSONObject())
                                        invoiceId = result.optString("invoice_id")
                                        paymentUrl = result.optString("payment_url")
                                        invoiceInfo = "فاکتور #$invoiceId\nمبلغ: ${result.optString("amount_rial")} ریال\nوضعیت: ${result.optString("status")}\nاطلاعات پرداخت: ${result.optString("bank_details")}"
                                        status = if (paymentUrl.isNotBlank()) "فاکتور ساخته شد؛ پرداخت را در درگاه انجام بده." else "فاکتور ساخته شد؛ اطلاعات پرداخت را بررسی کن."
                                    } catch (e: Exception) { status = e.message ?: "ساخت فاکتور ناموفق بود." }
                                    busy = false
                                }
                            }, modifier = Modifier.fillMaxWidth()) { Text("ساخت فاکتور شارژ $selectedPackage توکن") }
                            if (invoiceInfo.isNotBlank()) {
                                Text(invoiceInfo, color = Color(0xFFB7C2DA))
                                if (paymentUrl.startsWith("https://")) {
                                    Button(onClick = {
                                        localContext.startActivity(Intent(Intent.ACTION_VIEW, Uri.parse(paymentUrl)))
                                    }, modifier = Modifier.fillMaxWidth()) { Text("رفتن به درگاه پرداخت") }
                                }
                                Button(enabled = !busy && invoiceId.isNotBlank(), onClick = {
                                    scope.launch {
                                        busy = true
                                        try {
                                            val result = api("/v1/wallet/invoice/$invoiceId/verify", "POST", JSONObject())
                                            status = "وضعیت فاکتور: ${result.optString("status")}"
                                            if (result.optString("status") == "approved") { refresh(); invoiceInfo = "پرداخت تأیید شد؛ ${result.optString("tokens")} توکن به کیف پول اضافه شد." }
                                        } catch (e: Exception) { status = e.message ?: "بررسی پرداخت ناموفق بود." }
                                        busy = false
                                    }
                                }, modifier = Modifier.fillMaxWidth()) { Text("بررسی وضعیت پرداخت") }
                            }
                            Button(onClick = {
                                scope.launch { busy = true; try { refresh(); status = "کیف پول به‌روزرسانی شد." } catch(e: Exception) { status = e.message ?: "خطا" }; busy = false }
                            }, modifier = Modifier.fillMaxWidth()) { Text("به‌روزرسانی موجودی") }
                            OutlinedButton(onClick = {
                                scope.launch { try { api("/v1/auth/session", "DELETE") } catch (_: Exception) { }; clearToken(); token = null; userId = ""; balance = "—"; lines.clear(); isAdmin = false; tab = "chat"; adminSummary = null; status = "اتصال این دستگاه قطع شد." }
                            }, modifier = Modifier.fillMaxWidth()) { Text("قطع اتصال حساب") }
                        }
                    }
                }
            }
            Spacer(Modifier.height(10.dp))
            Text(status, color = Color(0xFF9BA7C4), fontSize = 12.sp)
            if (token != null) {
                TextButton(onClick = {
                    showSupport = !showSupport
                    if (showSupport) scope.launch {
                        try { supportTickets = api("/v1/support").optJSONArray("tickets") }
                        catch (e: Exception) { status = e.message ?: "پشتیبانی در دسترس نیست." }
                    }
                }) { Icon(Icons.Default.SupportAgent, null); Spacer(Modifier.width(6.dp)); Text("پشتیبانی و تیکت‌ها") }
                if (showSupport) {
                    OutlinedTextField(value = supportSubject, onValueChange = { supportSubject = it.take(120) }, modifier = Modifier.fillMaxWidth(), label = { Text("عنوان درخواست") }, singleLine = true)
                    OutlinedTextField(value = supportMessage, onValueChange = { supportMessage = it.take(4000) }, modifier = Modifier.fillMaxWidth(), label = { Text("شرح مشکل") }, minLines = 2, maxLines = 4)
                    Button(enabled = !busy && supportSubject.length >= 3 && supportMessage.length >= 5, onClick = {
                        scope.launch {
                            busy = true
                            try {
                                val result = api("/v1/support", "POST", JSONObject().put("subject", supportSubject).put("message", supportMessage))
                                status = "درخواست پشتیبانی #${result.optString("ticket_id")} ثبت شد."
                                supportSubject = ""; supportMessage = ""
                                supportTickets = api("/v1/support").optJSONArray("tickets")
                            } catch (e: Exception) { status = e.message ?: "ثبت درخواست ناموفق بود." }
                            busy = false
                        }
                    }, modifier = Modifier.fillMaxWidth()) { Text("ثبت درخواست پشتیبانی") }
                    val tickets = supportTickets
                    if (tickets != null) {
                        LazyColumn(Modifier.heightIn(max = 140.dp)) {
                            items(tickets.length()) { index ->
                                val ticket = tickets.optJSONObject(index) ?: JSONObject()
                                Text("#${ticket.optString("id")} · ${ticket.optString("subject")} · ${ticket.optString("status")}", color = Color(0xFFB7C2DA), fontSize = 12.sp)
                                if (ticket.optString("admin_reply").isNotBlank()) Text("پاسخ: ${ticket.optString("admin_reply")}", fontSize = 12.sp)
                            }
                        }
                    }
                }
            }
        }
    }
}

@Composable
private fun StatCard(title: String, value: String, modifier: Modifier = Modifier, icon: androidx.compose.ui.graphics.vector.ImageVector) {
    Card(modifier, colors = CardDefaults.cardColors(containerColor = MaterialTheme.colorScheme.surface), shape = RoundedCornerShape(18.dp)) {
        Column(Modifier.padding(14.dp), verticalArrangement = Arrangement.spacedBy(6.dp)) {
            Icon(icon, null, tint = MaterialTheme.colorScheme.secondary)
            Text(title, color = Color(0xFFB7C2DA), fontSize = 12.sp)
            Text(value, fontWeight = FontWeight.Bold, fontSize = 16.sp, maxLines = 2)
        }
    }
}
