package com.drnai.app

import android.os.Bundle
import android.graphics.Bitmap
import android.graphics.BitmapFactory
import android.util.Base64
import android.content.ClipData
import android.content.ClipboardManager
import android.content.Context
import android.widget.Toast
import androidx.activity.ComponentActivity
import androidx.activity.compose.setContent
import androidx.compose.foundation.background
import androidx.compose.foundation.Image
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.verticalScroll
import androidx.compose.foundation.layout.*
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.items
import androidx.compose.foundation.lazy.LazyRow
import androidx.compose.foundation.lazy.rememberLazyListState
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.text.KeyboardOptions
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.filled.AccountBalanceWallet
import androidx.compose.material.icons.filled.Add
import androidx.compose.material.icons.filled.AutoAwesome
import androidx.compose.material.icons.filled.ContentCopy
import androidx.compose.material.icons.filled.History
import androidx.compose.material.icons.filled.Build
import androidx.compose.material.icons.filled.Image
import androidx.compose.material.icons.filled.Settings
import androidx.compose.material.icons.filled.Delete
import androidx.compose.material.icons.filled.Send
import androidx.compose.material.icons.filled.Chat
import androidx.compose.material.icons.filled.Refresh
import androidx.compose.material.icons.filled.SupportAgent
import androidx.compose.material3.*
import androidx.compose.runtime.*
import androidx.compose.ui.Alignment
import androidx.compose.ui.platform.LocalLayoutDirection
import androidx.compose.ui.unit.LayoutDirection
import androidx.compose.runtime.CompositionLocalProvider
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.text.style.TextAlign
import androidx.compose.ui.draw.clip
import androidx.compose.ui.Modifier
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.asImageBitmap
import androidx.compose.ui.layout.ContentScale
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.input.KeyboardType
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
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

private fun normalizeDigits(value: String): String {
    val fa = "۰۱۲۳۴۵۶۷۸۹"
    val ar = "٠١٢٣٤٥٦٧٨٩"
    return value.map { ch ->
        val fi = fa.indexOf(ch)
        val ai = ar.indexOf(ch)
        when {
            fi >= 0 -> ('0'.code + fi).toChar()
            ai >= 0 -> ('0'.code + ai).toChar()
            else -> ch
        }
    }.joinToString("")
}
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
                CompositionLocalProvider(LocalLayoutDirection provides LayoutDirection.Rtl) {
                    DrnApp(
                        getToken = { prefs.getString("token", null) },
                        saveToken = { prefs.edit().putString("token", it).apply() },
                        clearToken = { prefs.edit().remove("token").apply() }
                    )
                }
            }
        }
    }
}

@Composable
private fun DrnTheme(content: @Composable () -> Unit) {
    val bg = Color(0xFF080F1C)
    val panel = Color(0xFF121E30)
    MaterialTheme(
        colorScheme = darkColorScheme(
            primary = Color(0xFF6D7CFF),
            secondary = Color(0xFF55E0C5),
            background = bg,
            surface = panel,
            onBackground = Color(0xFFF2F4FF),
            onSurface = Color(0xFFF2F4FF)
        ),
        content = content
    )
}

private data class ChatLine(val role: String, val content: String)
private data class ChatConversation(val id: Int, val title: String)
private data class DrnModel(val id: String, val name: String, val tier: String, val available: Boolean, val requiredPlan: String = "")
private data class DrnPlan(val id: String, val price: Int, val days: Int, val dailyText: Int, val dailyImages: Int, val grant: Double)

@OptIn(ExperimentalMaterial3Api::class)
@Composable
private fun DrnApp(getToken: () -> String?, saveToken: (String) -> Unit, clearToken: () -> Unit) {
    val context = LocalContext.current
    var token by remember { mutableStateOf(getToken()) }
    var pairingCode by remember { mutableStateOf("") }
    var userId by remember { mutableStateOf("") }
    var balance by remember { mutableStateOf("—") }
    var model by remember { mutableStateOf("—") }
    var selectedModel by remember { mutableStateOf("") }
    var modelMenu by remember { mutableStateOf(false) }
    var thinking by remember { mutableStateOf(false) }
    var webSearch by remember { mutableStateOf(false) }
    var deepResearch by remember { mutableStateOf(false) }
    val models = remember { mutableStateListOf<DrnModel>() }
    val plans = remember { mutableStateListOf<DrnPlan>() }
    val imageModels = remember { mutableStateListOf<DrnModel>() }
    var selectedImageModel by remember { mutableStateOf("") }
    var imageModelMenu by remember { mutableStateOf(false) }
    var imagePrompt by remember { mutableStateOf("") }
    var generatedImage by remember { mutableStateOf("") }
    var generatedBitmap by remember { mutableStateOf<Bitmap?>(null) }
    var chatInput by remember { mutableStateOf("") }
    var status by remember { mutableStateOf("برای شروع، در تلگرام دستور /app_pair را ارسال کنید.") }
    var busy by remember { mutableStateOf(false) }
    var tab by remember { mutableStateOf("chat") }
    var activeConversationId by remember { mutableStateOf<Int?>(null) }
    val conversations = remember { mutableStateListOf<ChatConversation>() }
    val lines = remember { mutableStateListOf<ChatLine>() }
    val scope = rememberCoroutineScope()
    val chatListState = rememberLazyListState()

    LaunchedEffect(lines.size, busy) {
        if (lines.isNotEmpty()) chatListState.animateScrollToItem(lines.size - 1)
    }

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

    suspend fun decodeGeneratedImage(value: String): Bitmap? = withContext(Dispatchers.IO) {
        val bytes = when {
            value.startsWith("data:image/") -> Base64.decode(value.substringAfter(","), Base64.DEFAULT)
            value.startsWith("https://") || value.startsWith("http://") -> {
                http.newCall(Request.Builder().url(value).get().build()).execute().use { response ->
                    if (!response.isSuccessful) throw IOException("دریافت تصویر ناموفق بود: HTTP " + response.code)
                    val body = response.body ?: throw IOException("فایل تصویر خالی است.")
                    if (body.contentLength() > 15L * 1024L * 1024L) throw IOException("حجم تصویر بیش از حد مجاز است.")
                    body.bytes()
                }
            }
            else -> null
        }
        if (bytes == null) null else BitmapFactory.decodeByteArray(bytes, 0, bytes.size)
    }

    suspend fun refresh() {
        val me = api("/me")
        userId = me.optString("user_id")
        val wallet = me.optJSONObject("wallet")
        balance = wallet?.optString("balance", "0") ?: "0"
        val m = api("/models")
        val rows = m.optJSONArray("models") ?: JSONArray()
        models.clear()
        for (i in 0 until rows.length()) {
            val item = rows.optJSONObject(i) ?: continue
            models.add(DrnModel(item.optString("id"), item.optString("name", item.optString("id")),
                item.optString("tier", "free"), item.optBoolean("available", false), item.optString("required_plan")))
        }
        if (selectedModel.isBlank() || models.none { it.id == selectedModel }) {
            selectedModel = models.firstOrNull { it.available }?.id ?: ""
        }
        model = models.firstOrNull { it.id == selectedModel }?.name ?: "مدلی در دسترس نیست"
        val imageRows = m.optJSONArray("image_models") ?: JSONArray()
        imageModels.clear()
        for (i in 0 until imageRows.length()) {
            val item = imageRows.optJSONObject(i) ?: continue
            imageModels.add(DrnModel(item.optString("id"), item.optString("name", item.optString("id")),
                "image", item.optBoolean("available", false), item.optString("required_plan")))
        }
        if (selectedImageModel.isBlank() || imageModels.none { it.id == selectedImageModel }) {
            selectedImageModel = imageModels.firstOrNull { it.available }?.id ?: ""
        }
        val subscriptionData = api("/subscriptions")
        val planRows = subscriptionData.optJSONArray("plans") ?: JSONArray()
        plans.clear()
        for (i in 0 until planRows.length()) {
            val p = planRows.optJSONObject(i) ?: continue
            plans.add(DrnPlan(p.optString("id"), p.optInt("price_toman"), p.optInt("duration_days"),
                p.optInt("daily_text"), p.optInt("daily_image_generation"), p.optDouble("wallet_grant")))
        }
    }

    suspend fun loadConversations() {
        val result = api("/chats")
        val rows = result.optJSONArray("items") ?: JSONArray()
        conversations.clear()
        for (i in 0 until rows.length()) {
            val item = rows.optJSONObject(i) ?: continue
            conversations.add(ChatConversation(item.optInt("id"), item.optString("title", "گفت‌وگوی جدید")))
        }
    }

    suspend fun loadHistory(conversationId: Int) {
        val result = api("/chats/$conversationId/messages")
        val rows = result.optJSONArray("items") ?: JSONArray()
        lines.clear()
        for (i in 0 until rows.length()) {
            val item = rows.optJSONObject(i) ?: continue
            lines.add(ChatLine(item.optString("role"), item.optString("content")))
        }
    }

    suspend fun createConversation() {
        val result = api("/chats", "POST", JSONObject())
        val id = result.optInt("id")
        activeConversationId = id
        lines.clear()
        loadConversations()
    }

    LaunchedEffect(token) {
        if (token != null) {
            try {
                refresh()
                loadConversations()
                if (conversations.isNotEmpty()) {
                    activeConversationId = conversations.first().id
                    loadHistory(conversations.first().id)
                } else createConversation()
                status = "اتصال برقرار است."
            }
            catch (e: Exception) { status = e.message ?: "ارتباط با Backend برقرار نشد." }
        }
    }

    Surface(Modifier.fillMaxSize(), color = MaterialTheme.colorScheme.background) {
        Column(Modifier.fillMaxSize().padding(18.dp)) {
            Row(verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.SpaceBetween, modifier = Modifier.fillMaxWidth()) {
                Column {
                    Text("Drn AI", fontSize = 28.sp, fontWeight = FontWeight.Bold)
                    Text("نسخه اپ 3.9.0 • هسته 4.1.33", color = Color(0xFF9BA7C4), fontSize = 12.sp)
                }
                AssistChip(onClick = {
                    scope.launch { busy = true; try { refresh(); status = "به‌روزرسانی شد." } catch(e: Exception) { status = e.message ?: "خطا" }; busy = false }
                }, label = { Text("تازه‌سازی") }, leadingIcon = { Icon(Icons.Default.Refresh, null) })
            }
            Spacer(Modifier.height(14.dp))
            if (token == null) {
                Card(colors = CardDefaults.cardColors(containerColor = MaterialTheme.colorScheme.surface), shape = RoundedCornerShape(22.dp)) {
                    Column(Modifier.padding(18.dp), verticalArrangement = Arrangement.spacedBy(12.dp)) {
                        Box(Modifier.fillMaxWidth(), contentAlignment = Alignment.Center) {
                            Box(Modifier.size(76.dp).clip(RoundedCornerShape(26.dp)).background(Color(0xFF26365A)), contentAlignment = Alignment.Center) {
                                Icon(Icons.Default.AutoAwesome, null, tint = Color(0xFF65E6D0), modifier = Modifier.size(38.dp))
                            }
                        }
                        Text("به Drn AI خوش آمدی", modifier = Modifier.fillMaxWidth(), fontSize = 23.sp, fontWeight = FontWeight.Bold, textAlign = TextAlign.Center)
                        Text("یک دستیار هوشمند، با هویت مستقل Drn AI", modifier = Modifier.fillMaxWidth(), color = Color(0xFFB7C2DA), textAlign = TextAlign.Center, fontSize = 13.sp)
                        HorizontalDivider(color = Color(0xFF293650))
                        Text("ورود امن با تلگرام", fontSize = 17.sp, fontWeight = FontWeight.SemiBold)
                        Text("۱. در گفت‌وگوی خصوصی ربات Drn AI دستور /app_pair را بفرست.\n۲. کد ۸ رقمی را اینجا وارد کن.\n۳. اتصال امن به همان حساب تلگرام برقرار می‌شود.", color = Color(0xFFB7C2DA), lineHeight = 22.sp, fontSize = 13.sp)
                        OutlinedTextField(
                            value = pairingCode, onValueChange = { pairingCode = normalizeDigits(it).filter { ch -> ch in "0123456789" }.take(8) },
                            label = { Text("کد ۸ رقمی تلگرام") }, supportingText = { Text("اعداد فارسی و انگلیسی پذیرفته می‌شوند") }, keyboardOptions = KeyboardOptions(keyboardType = KeyboardType.Number),
                            modifier = Modifier.fillMaxWidth(), singleLine = true
                        )
                        Button(
                            enabled = pairingCode.length == 8 && !busy,
                            onClick = {
                                scope.launch {
                                    busy = true
                                    try {
                                        val payload = JSONObject().put("code", pairingCode)
                                        val result = api("/auth/telegram-login", "POST", payload, false)
                                        val newToken = result.optString("access_token").ifBlank { result.optString("token") }
                                        if (newToken.length < 30) throw IOException("پاسخ سرور معتبر نیست؛ Backend را به‌روزرسانی و دوباره اجرا کنید.")
                                        saveToken(newToken); token = newToken; pairingCode = ""
                                        status = "اتصال با موفقیت انجام شد."
                                    } catch (e: Exception) { status = e.message ?: "خطا در اتصال" }
                                    busy = false
                                }
                            }, modifier = Modifier.fillMaxWidth()
                        ) { Text(if (busy) "در حال اتصال..." else "ورود به Drn AI") }
                    }
                }
            } else {
                Row(Modifier.fillMaxWidth(), verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.SpaceBetween) {
                    Column {
                        Text("سلام 👋", fontSize = 22.sp, fontWeight = FontWeight.Bold)
                        Text("آماده‌ای شروع کنیم؟", color = Color(0xFF9BA7C4), fontSize = 13.sp)
                    }
                    Row {
                        IconButton(onClick = {
                            scope.launch {
                                busy = true
                                try { createConversation(); status = "گفت‌وگوی جدید آماده است." }
                                catch (e: Exception) { status = e.message ?: "خطا" }
                                busy = false
                            }
                        }) { Icon(Icons.Default.Add, "گفت‌وگوی جدید", tint = MaterialTheme.colorScheme.secondary) }
                        IconButton(onClick = {
                            scope.launch { busy = true; try { refresh(); loadConversations(); activeConversationId?.let { loadHistory(it) }; status = "به‌روزرسانی شد." } catch(e: Exception) { status = e.message ?: "خطا" }; busy = false }
                        }) { Icon(Icons.Default.Refresh, "تازه‌سازی") }
                    }
                }
                Row(horizontalArrangement = Arrangement.spacedBy(8.dp), verticalAlignment = Alignment.CenterVertically) {
                    Box {
                        AssistChip(onClick = { modelMenu = true }, label = { Text(model, maxLines = 1) }, leadingIcon = { Icon(Icons.Default.AutoAwesome, null) })
                        DropdownMenu(expanded = modelMenu, onDismissRequest = { modelMenu = false }) {
                            models.forEach { item ->
                                DropdownMenuItem(
                                    text = { Column {
                                        Text(item.name)
                                        Text(if (item.tier == "paid") "پولی • ${if (item.available) "قابل استفاده" else "نیازمند ${item.requiredPlan.uppercase()}"}" else "رایگان",
                                            fontSize = 10.sp, color = Color(0xFF9BA7C4))
                                    } },
                                    enabled = item.available,
                                    onClick = { selectedModel = item.id; model = item.name; modelMenu = false }
                                )
                            }
                        }
                    }
                    AssistChip(onClick = { tab = "wallet" }, label = { Text("$balance توکن") }, leadingIcon = { Icon(Icons.Default.AccountBalanceWallet, null) })
                }
                Row(horizontalArrangement = Arrangement.spacedBy(5.dp)) {
                    FilterChip(selected = thinking, onClick = { thinking = !thinking }, label = { Text("تفکر پیشرفته") })
                    FilterChip(selected = webSearch, onClick = { webSearch = !webSearch; if (webSearch) deepResearch = false }, label = { Text("وب‌سرچ") })
                    FilterChip(selected = deepResearch, onClick = { deepResearch = !deepResearch; if (deepResearch) webSearch = false }, label = { Text("تحقیق عمیق") })
                }
                if (tab == "chat" && conversations.isNotEmpty()) {
                    LazyRow(horizontalArrangement = Arrangement.spacedBy(6.dp), contentPadding = PaddingValues(vertical = 4.dp)) {
                        items(conversations) { conversation ->
                            AssistChip(
                                onClick = {
                                    scope.launch {
                                        busy = true
                                        try {
                                            activeConversationId = conversation.id
                                            loadHistory(conversation.id)
                                        } catch (e: Exception) { status = e.message ?: "خطا در بارگذاری گفتگو" }
                                        busy = false
                                    }
                                },
                                label = { Text(conversation.title, maxLines = 1) },
                                leadingIcon = { if (conversation.id == activeConversationId) Icon(Icons.Default.Chat, null) }
                            )
                        }
                    }
                }
                Spacer(Modifier.height(12.dp))
                Spacer(Modifier.height(10.dp))
                if (tab == "chat") {
                    LazyColumn(
                        state = chatListState,
                        modifier = Modifier.weight(1f).fillMaxWidth(),
                        verticalArrangement = Arrangement.spacedBy(14.dp),
                        contentPadding = PaddingValues(vertical = 12.dp)
                    ) {
                        if (lines.isEmpty()) {
                            item {
                                Column(Modifier.fillMaxWidth().padding(top = 42.dp), horizontalAlignment = Alignment.CenterHorizontally, verticalArrangement = Arrangement.spacedBy(12.dp)) {
                                    Box(Modifier.size(64.dp).clip(RoundedCornerShape(22.dp)).background(Color(0xFF252B4A)), contentAlignment = Alignment.Center) {
                                        Icon(Icons.Default.AutoAwesome, null, tint = MaterialTheme.colorScheme.secondary, modifier = Modifier.size(32.dp))
                                    }
                                    Text("چه کاری از دستم برمیاد؟", fontSize = 21.sp, fontWeight = FontWeight.Bold, textAlign = TextAlign.Center)
                                    Text("سؤال بپرس، ایده‌پردازی کن، متن بنویس یا کدت رو بررسی کن.", color = Color(0xFF9BA7C4), textAlign = TextAlign.Center, fontSize = 13.sp)
                                }
                            }
                        }
                        items(lines) { line ->
                            val mine = line.role == "user"
                            Column(Modifier.fillMaxWidth(), horizontalAlignment = if (mine) Alignment.End else Alignment.Start, verticalArrangement = Arrangement.spacedBy(5.dp)) {
                                Row(verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(6.dp)) {
                                    if (!mine) Icon(Icons.Default.AutoAwesome, null, tint = MaterialTheme.colorScheme.secondary, modifier = Modifier.size(16.dp))
                                    Text(if (mine) "شما" else "Drn AI", color = Color(0xFF9BA7C4), fontSize = 11.sp, fontWeight = FontWeight.Medium)
                                }
                                Surface(
                                    modifier = Modifier.fillMaxWidth(if (mine) 0.88f else 1f),
                                    color = if (mine) Color(0xFF28385A) else Color.Transparent,
                                    shape = RoundedCornerShape(18.dp),
                                    tonalElevation = if (mine) 1.dp else 0.dp
                                ) { Text(line.content, Modifier.padding(horizontal = 14.dp, vertical = 12.dp), lineHeight = 23.sp, fontSize = 15.sp) }
                                if (!mine) {
                                    val context = LocalContext.current
                                    TextButton(onClick = {
                                        val clipboard = context.getSystemService(Context.CLIPBOARD_SERVICE) as ClipboardManager
                                        clipboard.setPrimaryClip(ClipData.newPlainText("Drn AI", line.content))
                                        Toast.makeText(context, "متن کپی شد", Toast.LENGTH_SHORT).show()
                                    }, contentPadding = PaddingValues(horizontal = 8.dp, vertical = 0.dp)) {
                                        Icon(Icons.Default.ContentCopy, null, modifier = Modifier.size(14.dp))
                                        Spacer(Modifier.width(5.dp))
                                        Text("کپی پاسخ", fontSize = 11.sp)
                                    }
                                }
                            }
                        }
                        if (busy) {
                            item {
                                Row(Modifier.fillMaxWidth().padding(8.dp), verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(10.dp)) {
                                    CircularProgressIndicator(Modifier.size(18.dp), strokeWidth = 2.dp)
                                    Text("Drn AI در حال فکر کردن است...", color = Color(0xFF9BA7C4), fontSize = 12.sp)
                                }
                            }
                        }
                    }
                    Surface(Modifier.fillMaxWidth().navigationBarsPadding(), color = MaterialTheme.colorScheme.surface, shape = RoundedCornerShape(24.dp), tonalElevation = 3.dp) {
                        Row(Modifier.padding(8.dp), verticalAlignment = Alignment.Bottom, horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                            OutlinedTextField(
                                value = chatInput, onValueChange = { chatInput = it },
                                modifier = Modifier.weight(1f), placeholder = { Text("پیامت را بنویس...") },
                                maxLines = 5, shape = RoundedCornerShape(18.dp)
                            )
                            IconButton(
                                enabled = chatInput.isNotBlank() && !busy,
                                onClick = {
                                    val msg = chatInput.trim()
                                    chatInput = ""
                                    lines.add(ChatLine("user", msg))
                                    scope.launch {
                                        busy = true
                                        try {
                                            val conversationId = activeConversationId ?: throw IOException("ابتدا گفت‌وگوی جدید بسازید.")
                                            val result = api("/chat", "POST", JSONObject()
                                            .put("text", msg).put("model", selectedModel)
                                            .put("conversation_id", conversationId)
                                            .put("thinking", thinking).put("web_search", webSearch).put("deep_research", deepResearch))
                                            lines.add(ChatLine("assistant", result.optString("answer")))
                                            loadConversations()
                                            balance = api("/me").optJSONObject("wallet")?.optString("balance", balance) ?: balance
                                        } catch (e: Exception) {
                                            lines.add(ChatLine("assistant", "⚠️ ${e.message ?: "خطا"}"))
                                        }
                                        busy = false
                                    }
                                },
                                modifier = Modifier.size(52.dp).clip(RoundedCornerShape(18.dp)).background(MaterialTheme.colorScheme.primary)
                            ) { Icon(Icons.Default.Send, "ارسال", tint = Color.White) }
                        }
                    }
                } else if (tab == "wallet") {
                    Card(colors = CardDefaults.cardColors(containerColor = MaterialTheme.colorScheme.surface), shape = RoundedCornerShape(20.dp)) {
                        Column(Modifier.padding(16.dp), verticalArrangement = Arrangement.spacedBy(10.dp)) {
                            Text("کیف پول Drn AI", fontSize = 20.sp, fontWeight = FontWeight.Bold)
                            Text("موجودی: $balance توکن")
                            Text("خرید و مصرف توکن‌ها از همان حساب متصل به ربات تلگرام مدیریت می‌شود.", color = Color(0xFFB7C2DA))
                            Button(onClick = {
                                scope.launch { busy = true; try { refresh(); status = "کیف پول به‌روزرسانی شد." } catch(e: Exception) { status = e.message ?: "خطا" }; busy = false }
                            }, modifier = Modifier.fillMaxWidth()) { Text("به‌روزرسانی موجودی") }
                            Text("اشتراک‌ها", fontSize = 17.sp, fontWeight = FontWeight.Bold)
                            plans.filter { it.id != "free" }.forEach { p ->
                                HorizontalDivider(color = Color(0xFF293650))
                                Row(Modifier.fillMaxWidth(), verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.SpaceBetween) {
                                    Column(Modifier.weight(1f)) {
                                        Text(p.id.uppercase(), fontWeight = FontWeight.Bold, color = MaterialTheme.colorScheme.secondary)
                                        Text("${p.dailyText} پیام و ${p.dailyImages} تولید تصویر در روز • ${p.days} روز", fontSize = 11.sp, color = Color(0xFFB7C2DA))
                                        Text("اعتبار کیف پول: ${p.grant} Drn", fontSize = 11.sp, color = Color(0xFFB7C2DA))
                                    }
                                    Column(horizontalAlignment = Alignment.End) {
                                        Text("%,d تومان".format(p.price), fontWeight = FontWeight.SemiBold)
                                        TextButton(enabled = !busy, onClick = {
                                            scope.launch {
                                                busy = true
                                                try {
                                                    val invoice = api("/subscriptions/purchase", "POST", JSONObject().put("plan", p.id))
                                                    val url = invoice.optString("payment_url")
                                                    if (url.startsWith("http")) context.startActivity(android.content.Intent(android.content.Intent.ACTION_VIEW, android.net.Uri.parse(url)))
                                                    status = "فاکتور #${invoice.optInt("invoice_id")} ایجاد شد؛ پرداخت را تکمیل کنید."
                                                } catch (e: Exception) { status = e.message ?: "ایجاد فاکتور ناموفق بود." }
                                                busy = false
                                            }
                                        }) { Text("خرید") }
                                    }
                                }
                            }
                            OutlinedButton(onClick = {
                                clearToken(); token = null; userId = ""; balance = "—"; lines.clear()
                            }, modifier = Modifier.fillMaxWidth()) { Text("قطع اتصال حساب") }
                        }
                    }
            } else if (tab == "history") {
                Column(Modifier.weight(1f).fillMaxWidth()) {
                    Text("تاریخچه گفتگوها", fontSize = 22.sp, fontWeight = FontWeight.Bold)
                    Text("مکالمات ذخیره‌شده در حساب متصل شما", color = Color(0xFF9BA7C4), fontSize = 12.sp)
                    Spacer(Modifier.height(12.dp))
                    if (conversations.isEmpty()) {
                        Text("هنوز گفت‌وگویی ذخیره نشده است.", color = Color(0xFF9BA7C4))
                    } else {
                        LazyColumn(verticalArrangement = Arrangement.spacedBy(8.dp)) {
                            items(conversations) { conversation ->
                                Card(colors = CardDefaults.cardColors(containerColor = MaterialTheme.colorScheme.surface),
                                    shape = RoundedCornerShape(16.dp), modifier = Modifier.fillMaxWidth()) {
                                    Row(Modifier.padding(12.dp), verticalAlignment = Alignment.CenterVertically) {
                                        Column(Modifier.weight(1f)) {
                                            Text(conversation.title, fontWeight = FontWeight.SemiBold, maxLines = 2)
                                            Text("گفت‌وگوی Drn AI", color = Color(0xFF9BA7C4), fontSize = 11.sp)
                                        }
                                        TextButton(onClick = {
                                            scope.launch {
                                                busy = true
                                                try { activeConversationId = conversation.id; loadHistory(conversation.id); tab = "chat" }
                                                catch (e: Exception) { status = e.message ?: "بارگذاری گفتگو ناموفق بود." }
                                                busy = false
                                            }
                                        }) { Text("بازکردن") }
                                        IconButton(onClick = {
                                            scope.launch {
                                                busy = true
                                                try {
                                                    api("/chats/" + conversation.id.toString(), "DELETE")
                                                    loadConversations()
                                                    if (activeConversationId == conversation.id) { activeConversationId = null; lines.clear() }
                                                    status = "گفت‌وگو حذف شد."
                                                } catch (e: Exception) { status = e.message ?: "حذف گفتگو ناموفق بود." }
                                                busy = false
                                            }
                                        }) { Icon(Icons.Default.Delete, "حذف", tint = Color(0xFFFF7B86)) }
                                    }
                                }
                            }
                        }
                    }
                }
            } else if (tab == "tools") {
                Column(Modifier.weight(1f).fillMaxWidth().verticalScroll(rememberScrollState())) {
                    Text("ابزارهای هوشمند", fontSize = 22.sp, fontWeight = FontWeight.Bold)
                    Text("ابزارهای متصل به سرویس واقعی Drn AI", color = Color(0xFF9BA7C4), fontSize = 12.sp)
                    Spacer(Modifier.height(14.dp))
                    Card(colors = CardDefaults.cardColors(containerColor = MaterialTheme.colorScheme.surface), shape = RoundedCornerShape(18.dp)) {
                        Column(Modifier.padding(16.dp), verticalArrangement = Arrangement.spacedBy(10.dp)) {
                            Row(verticalAlignment = Alignment.CenterVertically) {
                                Icon(Icons.Default.Image, null, tint = MaterialTheme.colorScheme.secondary)
                                Spacer(Modifier.width(8.dp))
                                Text("تولید تصویر", fontSize = 18.sp, fontWeight = FontWeight.Bold)
                            }
                            Text("تولید تصویر از طریق مدل‌های فعال حساب شما؛ سهمیه و هزینه توسط Backend محاسبه می‌شود.", color = Color(0xFFB7C2DA), fontSize = 12.sp)
                            Box {
                                OutlinedButton(onClick = { imageModelMenu = true }, modifier = Modifier.fillMaxWidth()) {
                                    Text(imageModels.firstOrNull { it.id == selectedImageModel }?.name ?: "مدل تصویر در دسترس نیست")
                                }
                                DropdownMenu(expanded = imageModelMenu, onDismissRequest = { imageModelMenu = false }) {
                                    imageModels.forEach { item ->
                                        DropdownMenuItem(
                                            text = { Column {
                                                Text(item.name)
                                                Text(if (item.available) "قابل استفاده" else "نیازمند " + item.requiredPlan.uppercase(),
                                                    color = Color(0xFF9BA7C4), fontSize = 10.sp)
                                            } },
                                            enabled = item.available,
                                            onClick = { selectedImageModel = item.id; imageModelMenu = false }
                                        )
                                    }
                                }
                            }
                            OutlinedTextField(value = imagePrompt, onValueChange = { imagePrompt = it },
                                modifier = Modifier.fillMaxWidth(), minLines = 3, maxLines = 5,
                                label = { Text("توضیح تصویری که می‌خواهی بسازی") })
                            Button(enabled = !busy && imagePrompt.trim().length >= 3 && selectedImageModel.isNotBlank() &&
                                imageModels.any { it.id == selectedImageModel && it.available },
                                onClick = {
                                    val prompt = imagePrompt.trim()
                                    scope.launch {
                                        busy = true
                                        generatedImage = ""
                                        generatedBitmap = null
                                        try {
                                            val result = api("/images/generate", "POST",
                                                JSONObject().put("prompt", prompt).put("model", selectedImageModel))
                                            generatedImage = result.optString("image")
                                            if (generatedImage.isBlank()) throw IOException("سرور تصویر معتبری برنگرداند.")
                                            generatedBitmap = decodeGeneratedImage(generatedImage)
                                            if (generatedBitmap == null) throw IOException("داده تصویر قابل نمایش نیست؛ خروجی خام دریافت شد.")
                                            val me = api("/me")
                                            balance = me.optJSONObject("wallet")?.optString("balance", balance) ?: balance
                                            status = "تصویر با موفقیت تولید شد."
                                        } catch (e: Exception) { status = e.message ?: "تولید تصویر ناموفق بود." }
                                        busy = false
                                    }
                                }, modifier = Modifier.fillMaxWidth()) {
                                if (busy) CircularProgressIndicator(Modifier.size(18.dp), strokeWidth = 2.dp)
                                else Text("تولید تصویر")
                            }
                            if (generatedImage.isNotBlank()) {
                                generatedBitmap?.let { bitmap ->
                                    Image(bitmap = bitmap.asImageBitmap(), contentDescription = "تصویر تولیدشده توسط Drn AI",
                                        modifier = Modifier.fillMaxWidth().heightIn(min = 180.dp, max = 420.dp),
                                        contentScale = ContentScale.Fit)
                                }
                                TextButton(onClick = {
                                    val clipboard = context.getSystemService(Context.CLIPBOARD_SERVICE) as ClipboardManager
                                    clipboard.setPrimaryClip(ClipData.newPlainText("Drn AI image", generatedImage))
                                    Toast.makeText(context, "داده تصویر کپی شد", Toast.LENGTH_SHORT).show()
                                }) { Icon(Icons.Default.ContentCopy, null); Text("کپی داده تصویر") }
                            }
                        }
                    }
                    Spacer(Modifier.height(12.dp))
                    Card(colors = CardDefaults.cardColors(containerColor = MaterialTheme.colorScheme.surface), shape = RoundedCornerShape(18.dp)) {
                        Column(Modifier.padding(16.dp)) {
                            Text("تحقیق وب و Deep Research", fontWeight = FontWeight.Bold)
                            Text("از داخل صفحه گفت‌وگو فعال می‌شوند و دسترسی آن‌ها طبق پلن حساب کنترل می‌شود.", color = Color(0xFF9BA7C4), fontSize = 12.sp)
                            TextButton(onClick = { tab = "chat"; webSearch = true; deepResearch = false }) { Text("شروع جست‌وجوی وب") }
                            TextButton(onClick = { tab = "chat"; deepResearch = true; webSearch = false }) { Text("شروع تحقیق عمیق") }
                        }
                    }
                }
            } else {
                Column(Modifier.weight(1f).fillMaxWidth().verticalScroll(rememberScrollState()), verticalArrangement = Arrangement.spacedBy(12.dp)) {
                    Text("تنظیمات", fontSize = 22.sp, fontWeight = FontWeight.Bold)
                    Card(colors = CardDefaults.cardColors(containerColor = MaterialTheme.colorScheme.surface), shape = RoundedCornerShape(18.dp)) {
                        Column(Modifier.padding(16.dp), verticalArrangement = Arrangement.spacedBy(8.dp)) {
                            Text("حساب متصل", fontWeight = FontWeight.Bold)
                            Text("شناسه تلگرام: " + userId.ifBlank { "—" }, color = Color(0xFFB7C2DA))
                            Text("هسته: Drn AI 4.1.33", color = Color(0xFFB7C2DA))
                            Text("اتصال محلی: 127.0.0.1:8765", color = Color(0xFFB7C2DA))
                            OutlinedButton(onClick = {
                                scope.launch {
                                    try { api("/auth/logout", "POST") } catch (_: Exception) { }
                                    clearToken(); token = null; userId = ""; balance = "—"; lines.clear(); conversations.clear()
                                    status = "از حساب خارج شدید."
                                }
                            }, modifier = Modifier.fillMaxWidth()) { Text("خروج از حساب") }
                        }
                    }
                    Text("قابلیت‌های فایل، تحلیل تصویر ورودی و دستیار صوتی در فازهای بعدی با API سازگار اضافه می‌شوند.",
                        color = Color(0xFF9BA7C4), fontSize = 12.sp)
                }
            }
            NavigationBar(containerColor = Color(0xFF101A2B), tonalElevation = 0.dp) {
                NavigationBarItem(selected = tab == "chat", onClick = { tab = "chat" }, icon = { Icon(Icons.Default.Chat, null) }, label = { Text("چت") })
                NavigationBarItem(selected = tab == "history", onClick = { tab = "history"; scope.launch { try { loadConversations() } catch (e: Exception) { status = e.message ?: "خطا" } } }, icon = { Icon(Icons.Default.History, null) }, label = { Text("تاریخچه") })
                NavigationBarItem(selected = tab == "tools", onClick = { tab = "tools" }, icon = { Icon(Icons.Default.Build, null) }, label = { Text("ابزارها") })
                NavigationBarItem(selected = tab == "wallet", onClick = { tab = "wallet" }, icon = { Icon(Icons.Default.AccountBalanceWallet, null) }, label = { Text("کیف پول") })
                NavigationBarItem(selected = tab == "settings", onClick = { tab = "settings" }, icon = { Icon(Icons.Default.Settings, null) }, label = { Text("تنظیمات") })
            }

            Spacer(Modifier.height(10.dp))
            Text(status, color = Color(0xFF9BA7C4), fontSize = 12.sp)
            if (token != null) {
                TextButton(onClick = {
                    scope.launch {
                        try {
                            status = "برای پشتیبانی به @Drnqx در تلگرام پیام بدهید."
                        } catch (e: Exception) { status = e.message ?: "پشتیبانی در دسترس نیست." }
                    }
                }) { Icon(Icons.Default.SupportAgent, null); Spacer(Modifier.width(6.dp)); Text("پشتیبانی @Drnqx") }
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
