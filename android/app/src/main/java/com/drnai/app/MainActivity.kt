package com.drnai.app

import android.os.Bundle
import android.content.ClipData
import android.content.ClipboardManager
import android.content.Context
import android.widget.Toast
import androidx.activity.ComponentActivity
import androidx.activity.compose.setContent
import androidx.compose.foundation.background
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
    val bg = Color(0xFF050507)
    val panel = Color(0xFF121216)
    MaterialTheme(
        colorScheme = darkColorScheme(
            primary = Color(0xFF8B45FF),
            secondary = Color(0xFFB58CFF),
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

@OptIn(ExperimentalMaterial3Api::class)
@Composable
private fun DrnApp(getToken: () -> String?, saveToken: (String) -> Unit, clearToken: () -> Unit) {
    var token by remember { mutableStateOf(getToken()) }
    var pairingCode by remember { mutableStateOf("") }
    var userId by remember { mutableStateOf("") }
    var balance by remember { mutableStateOf("—") }
    var model by remember { mutableStateOf("—") }
    var modelId by remember { mutableStateOf("") }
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

    suspend fun refresh() {
        val me = api("/v1/me")
        userId = me.optString("user_id")
        val wallet = api("/v1/wallet")
        balance = wallet.optString("balance", "0")
        val selected = api("/v1/models")
        modelId = selected.optString("model_id")
        model = selected.optString("model_label", modelId).ifBlank { "مدل انتخاب‌شده" }
    }

    suspend fun loadConversations() {
        // API 4.1.33 exposes a single persistent app history, not Telegram chat threads.
        conversations.clear()
        conversations.add(ChatConversation(1, "گفت‌وگوی Drn AI"))
    }

    suspend fun loadHistory(conversationId: Int) {
        val result = api("/v1/history")
        val rows = result.optJSONArray("messages") ?: JSONArray()
        lines.clear()
        for (i in 0 until rows.length()) {
            val item = rows.optJSONObject(i) ?: continue
            lines.add(ChatLine(item.optString("role"), item.optString("content")))
        }
    }

    suspend fun createConversation() {
        // The current 4.1.33 API has a single app history; never erase it when starting a new view.
        activeConversationId = 1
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
                    Text("نسخه 3.7.20", color = Color(0xFF9BA7C4), fontSize = 12.sp)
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
                    AssistChip(onClick = { tab = "chat" }, label = { Text(model, maxLines = 1) }, leadingIcon = { Icon(Icons.Default.AutoAwesome, null) })
                    AssistChip(onClick = { tab = "wallet" }, label = { Text("$balance توکن") }, leadingIcon = { Icon(Icons.Default.AccountBalanceWallet, null) })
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
                LazyRow(horizontalArrangement = Arrangement.spacedBy(7.dp), contentPadding = PaddingValues(vertical = 5.dp)) {
                    val sections = listOf("chat" to "گفت‌وگو", "tools" to "ابزارها", "history" to "تاریخچه", "wallet" to "کیف پول", "settings" to "تنظیمات", "account" to "حساب")
                    items(sections) { section ->
                        FilterChip(
                            selected = tab == section.first,
                            onClick = { tab = section.first },
                            label = { Text(section.second) }
                        )
                    }
                }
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
                                    Box(Modifier.size(64.dp).clip(RoundedCornerShape(22.dp)).background(Color(0xFF211431)), contentAlignment = Alignment.Center) {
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
                                    color = if (mine) Color(0xFF28183D) else Color.Transparent,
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
                                            val result = api("/v1/chat", "POST", JSONObject().put("message", msg))
                                            lines.add(ChatLine("assistant", result.optString("answer")))
                                            loadConversations()
                                            balance = api("/v1/wallet").optString("balance", balance)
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
                            Text("کیف پول به حساب مشترک ربات تلگرام متصل است.", color = Color(0xFFB7C2DA))
                            Button(onClick = {
                                scope.launch { busy = true; try { refresh(); status = "کیف پول به‌روزرسانی شد." } catch(e: Exception) { status = e.message ?: "خطا" }; busy = false }
                            }, modifier = Modifier.fillMaxWidth()) { Text("به‌روزرسانی موجودی") }
                        }
                    }
                } else if (tab == "history") {
                    Card(colors = CardDefaults.cardColors(containerColor = MaterialTheme.colorScheme.surface), shape = RoundedCornerShape(20.dp)) {
                        Column(Modifier.padding(16.dp), verticalArrangement = Arrangement.spacedBy(10.dp)) {
                            Text("تاریخچه گفتگو", fontSize = 20.sp, fontWeight = FontWeight.Bold)
                            Text("پیام‌های ذخیره‌شده این دستگاه و حساب متصل", color = Color(0xFFB7C2DA))
                            Text("تعداد پیام‌ها: ${lines.size}")
                            OutlinedButton(onClick = {
                                scope.launch { busy = true; try { api("/v1/history", "DELETE"); lines.clear(); status = "تاریخچه پاک شد." } catch(e: Exception) { status = e.message ?: "خطا" }; busy = false }
                            }, modifier = Modifier.fillMaxWidth()) { Text("پاک‌کردن تاریخچه") }
                            Button(onClick = { tab = "chat"; scope.launch { activeConversationId = 1; try { loadHistory(1) } catch(e: Exception) { status = e.message ?: "خطا" } } }, modifier = Modifier.fillMaxWidth()) { Text("بازگشت به گفتگو") }
                        }
                    }
                } else if (tab == "tools") {
                    Card(colors = CardDefaults.cardColors(containerColor = MaterialTheme.colorScheme.surface), shape = RoundedCornerShape(20.dp)) {
                        Column(Modifier.padding(16.dp), verticalArrangement = Arrangement.spacedBy(10.dp)) {
                            Text("ابزارهای هوش مصنوعی", fontSize = 20.sp, fontWeight = FontWeight.Bold)
                            Text("این ابزارها در رابط کاربری برنامه در نظر گرفته شده‌اند؛ برای فعال‌سازی واقعی باید API متناظر به هسته 4.1.33 اضافه و آزمایش شود.", color = Color(0xFFB7C2DA))
                            listOf("تولید تصویر", "تحلیل تصویر و بینایی", "ارسال و تحلیل فایل", "جست‌وجوی وب", "گفت‌وگوی صوتی", "تبدیل گفتار به متن").forEach { feature ->
                                OutlinedButton(onClick = { status = "$feature هنوز در API اپلیکیشن فعال نشده است." }, enabled = false, modifier = Modifier.fillMaxWidth()) { Text("$feature · به‌زودی") }
                            }
                        }
                    }
                } else if (tab == "settings") {
                    Card(colors = CardDefaults.cardColors(containerColor = MaterialTheme.colorScheme.surface), shape = RoundedCornerShape(20.dp)) {
                        Column(Modifier.padding(16.dp), verticalArrangement = Arrangement.spacedBy(10.dp)) {
                            Text("تنظیمات", fontSize = 20.sp, fontWeight = FontWeight.Bold)
                            Text("زبان رابط: فارسی", color = Color(0xFFB7C2DA))
                            Text("چیدمان: راست‌چین (RTL)", color = Color(0xFFB7C2DA))
                            Text("ظاهر: تیره", color = Color(0xFFB7C2DA))
                            Text("تنظیمات پیشرفته، حافظه، صدا و اعلان‌ها تا زمان پیاده‌سازی API مربوطه غیرفعال هستند.", color = Color(0xFFB7C2DA))
                        }
                    }
                } else {
                    Card(colors = CardDefaults.cardColors(containerColor = MaterialTheme.colorScheme.surface), shape = RoundedCornerShape(20.dp)) {
                        Column(Modifier.padding(16.dp), verticalArrangement = Arrangement.spacedBy(10.dp)) {
                            Text("حساب کاربری", fontSize = 20.sp, fontWeight = FontWeight.Bold)
                            Text("شناسه تلگرام: $userId")
                            Text("موجودی: $balance توکن")
                            Text("پشتیبانی: @Drnqx", color = Color(0xFFB7C2DA))
                            OutlinedButton(onClick = {
                                clearToken(); token = null; userId = ""; balance = "—"; lines.clear()
                            }, modifier = Modifier.fillMaxWidth()) { Text("خروج از حساب") }
                        }
                    }
                }
            }
            Spacer(Modifier.height(10.dp))
            Text(status, color = Color(0xFF9BA7C4), fontSize = 12.sp)
            if (token != null) {
                TextButton(onClick = {
                    scope.launch {
                        try {
                            status = "پشتیبانی: @Drnqx"
                        } catch (e: Exception) { status = e.message ?: "پشتیبانی در دسترس نیست." }
                    }
                }) { Icon(Icons.Default.SupportAgent, null); Spacer(Modifier.width(6.dp)); Text("پشتیبانی @Drnqx") }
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
