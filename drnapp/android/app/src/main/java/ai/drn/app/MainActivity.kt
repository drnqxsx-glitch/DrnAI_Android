package ai.drn.app

import android.content.Context
import android.content.Intent
import android.net.Uri
import android.provider.OpenableColumns
import android.util.Base64
import android.graphics.BitmapFactory
import android.app.Activity
import android.speech.RecognizerIntent
import android.os.Bundle
import androidx.activity.ComponentActivity
import androidx.activity.compose.setContent
import androidx.activity.compose.rememberLauncherForActivityResult
import androidx.activity.result.contract.ActivityResultContracts
import androidx.compose.foundation.*
import androidx.compose.foundation.layout.*
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.items
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.text.BasicTextField
import androidx.compose.foundation.text.KeyboardOptions
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.filled.*
import androidx.compose.material3.*
import androidx.compose.runtime.*
import androidx.compose.ui.*
import androidx.compose.ui.draw.*
import androidx.compose.ui.graphics.*
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.AnnotatedString
import androidx.compose.ui.platform.LocalClipboardManager
import androidx.compose.ui.platform.LocalLayoutDirection
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.graphics.asImageBitmap
import coil.compose.AsyncImage
import androidx.compose.ui.text.input.KeyboardType
import androidx.compose.ui.unit.*
import androidx.security.crypto.EncryptedSharedPreferences
import androidx.security.crypto.MasterKey
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.launch
import kotlinx.coroutines.delay
import kotlinx.coroutines.withContext
import okhttp3.MediaType.Companion.toMediaType
import okhttp3.MultipartBody
import okhttp3.OkHttpClient
import okhttp3.Request
import okhttp3.RequestBody.Companion.toRequestBody
import org.json.JSONArray
import org.json.JSONObject
import java.util.concurrent.TimeUnit

private val Bg=Color(0xFF0B1220)
private val Panel=Color(0xFF111C2B)
private val Panel2=Color(0xFF182638)
private val Mint=Color(0xFF2DD4BF)
private val InkText=Color(0xFFF3F7FA)
private val Muted=Color(0xFFA7B6C8)
private val Hairline=Color(0xFF29384A)

class MainActivity:ComponentActivity(){
    override fun onCreate(savedInstanceState:Bundle?){
        super.onCreate(savedInstanceState)
        window.statusBarColor=android.graphics.Color.rgb(11,18,32)
        window.navigationBarColor=android.graphics.Color.rgb(11,18,32)
        setContent { CompositionLocalProvider(LocalLayoutDirection provides LayoutDirection.Rtl) { DrnApp(this) } }
    }
}

private class SecureStore(context:Context){
    private val prefs by lazy {
        val key=MasterKey.Builder(context).setKeyScheme(MasterKey.KeyScheme.AES256_GCM).build()
        EncryptedSharedPreferences.create(context,"drn_secure",key,
            EncryptedSharedPreferences.PrefKeyEncryptionScheme.AES256_SIV,
            EncryptedSharedPreferences.PrefValueEncryptionScheme.AES256_GCM)
    }
    fun get(k:String)=prefs.getString(k,"")?:""
    fun put(k:String,v:String){prefs.edit().putString(k,v).apply()}
    fun remove(k:String){prefs.edit().remove(k).apply()}
}

private class DrnApi(private val store:SecureStore){
    private val client=OkHttpClient.Builder().connectTimeout(20,TimeUnit.SECONDS).readTimeout(180,TimeUnit.SECONDS).build()
    private val jsonType="application/json; charset=utf-8".toMediaType()
    fun base()=store.get("api_base").trim().trimEnd('/')
    fun setBase(v:String)=store.put("api_base",v.trim().trimEnd('/'))
    fun token()=store.get("token")
    fun saveToken(v:String)=store.put("token",v)
    fun clearToken()=store.remove("token")
    fun uploadDocument(context:Context, uri:Uri, conversationId:Long):JSONObject {
        val resolver=context.contentResolver
        var filename="document"
        resolver.query(uri,arrayOf(OpenableColumns.DISPLAY_NAME),null,null,null)?.use { cursor ->
            if(cursor.moveToFirst()) filename=cursor.getString(0)?:filename
        }
        val mime=resolver.getType(uri)?: "application/octet-stream"
        val bytes=resolver.openInputStream(uri)?.use { input ->
            java.io.ByteArrayOutputStream().use { output ->
                val buffer=ByteArray(8192)
                var total=0
                while(true){
                    val count=input.read(buffer)
                    if(count<0) break
                    total+=count
                    if(total>15*1024*1024) throw IllegalStateException("حداکثر حجم هر فایل ۱۵ مگابایت است.")
                    output.write(buffer,0,count)
                }
                output.toByteArray()
            }
        } ?: throw IllegalStateException("خواندن فایل انتخاب‌شده ممکن نشد.")
        val body=MultipartBody.Builder().setType(MultipartBody.FORM)
            .addFormDataPart("file",filename,bytes.toRequestBody(mime.toMediaType())).build()
        val request=Request.Builder().url(base()+"/files?conversation_id="+conversationId)
            .header("Accept","application/json").header("Authorization","Bearer "+token()).post(body).build()
        client.newCall(request).execute().use { response ->
            val raw=response.body?.string().orEmpty()
            val obj=try{JSONObject(raw)}catch(_:Exception){JSONObject()}
            if(!response.isSuccessful) throw IllegalStateException(obj.optString("detail").ifBlank{"خطای بارگذاری فایل "+response.code})
            return obj
        }
    }
    fun call(path:String,method:String="GET",body:JSONObject?=null,authorized:Boolean=true):JSONObject{
        val root=base()
        if(!root.startsWith("https://")&&!root.startsWith("http://")) throw IllegalStateException("آدرس API را وارد کنید.")
        val req=Request.Builder().url(root+path).header("Accept","application/json")
        if(authorized&&token().isNotBlank()) req.header("Authorization","Bearer ${token()}")
        if(method=="GET") req.get() else req.method(method,(body?:JSONObject()).toString().toRequestBody(jsonType))
        client.newCall(req.build()).execute().use { response ->
            val raw=response.body?.string().orEmpty()
            val obj=try{JSONObject(raw)}catch(_:Exception){JSONObject()}
            if(!response.isSuccessful) throw IllegalStateException(obj.optString("detail").ifBlank{"خطای سرور ${response.code}"})
            return obj
        }
    }
}

private data class ChatLine(val user:Boolean,val text:String)
private data class AttachmentOption(val id:String,val filename:String,val sizeBytes:Long)
private data class ModelOption(val id:String,val name:String,val tier:String,val allowed:Boolean,val required:String)
private data class PlanOption(val id:String,val price:Int,val textLimit:Int,val imageLimit:Int,val grant:Double)
private fun planLabel(id:String)=when(id.lowercase()){"free"->"رایگان";"go"->"گو";"plus"->"پلاس";"pro"->"پرو";"max"->"مکس";else->id}

@Composable
private fun DrnApp(context:Context){
    val store=remember{SecureStore(context)}
    val api=remember{DrnApi(store)}
    val scope=rememberCoroutineScope()
    var apiBase by remember{mutableStateOf(api.base().ifBlank{"http://127.0.0.1:8765"})}
    var logged by remember{mutableStateOf(api.token().isNotBlank())}
    var linked by remember{mutableStateOf(false)}
    var page by remember{mutableStateOf("chat")}
    var pairCode by remember{mutableStateOf("")}
    var busy by remember{mutableStateOf(false)}
    var error by remember{mutableStateOf("")}
    var notice by remember{mutableStateOf("")}
    var plan by remember{mutableStateOf("free")}
    var balance by remember{mutableStateOf(0.0)}
    var walletData by remember{mutableStateOf(JSONObject())}
    var preferences by remember{mutableStateOf(JSONObject().put("custom_instructions","").put("response_style","balanced").put("response_language","auto"))}
    var chatSearchGeneration by remember{mutableStateOf(0)}
    var textUsed by remember{mutableStateOf(0)}
    var textLimit by remember{mutableStateOf(0)}
    var imageUsed by remember{mutableStateOf(0)}
    var imageLimit by remember{mutableStateOf(0)}
    var expiry by remember{mutableStateOf("")}
    var models by remember{mutableStateOf(emptyList<ModelOption>())}
    var imageModels by remember{mutableStateOf(emptyList<ModelOption>())}
    var selectedModel by remember{mutableStateOf("")}
    var selectedImageModel by remember{mutableStateOf("")}
    var chats by remember{mutableStateOf(emptyList<JSONObject>())}
    var conversationId by remember{mutableStateOf(0L)}
    var messages by remember{mutableStateOf(emptyList<ChatLine>())}
    var prompt by remember{mutableStateOf("")}
    var attachments by remember{mutableStateOf(emptyList<AttachmentOption>())}
    var voiceLanguage by remember{mutableStateOf("fa-IR")}
    val voiceLauncher=rememberLauncherForActivityResult(ActivityResultContracts.StartActivityForResult()){ result ->
        if(result.resultCode==Activity.RESULT_OK){
            val spoken=result.data?.getStringArrayListExtra(RecognizerIntent.EXTRA_RESULTS)?.firstOrNull().orEmpty()
            if(spoken.isNotBlank()) prompt=listOf(prompt.trim(),spoken).filter{it.isNotBlank()}.joinToString(" ")
        }
    }
    var webSearch by remember{mutableStateOf(false)}
    var deepResearch by remember{mutableStateOf(false)}
    var thinking by remember{mutableStateOf(false)}
    var imagePrompt by remember{mutableStateOf("")}
    var imageResult by remember{mutableStateOf("")}
    var planItems by remember{mutableStateOf(emptyList<PlanOption>())}
    var invoiceId by remember{mutableStateOf(0)}
    var invoiceDetails by remember{mutableStateOf("")}
    var paymentUrl by remember{mutableStateOf("")}

    fun task(block:suspend()->Unit){
        if(busy)return
        busy=true;error="";notice=""
        scope.launch {
            try{block()}catch(e:Exception){error=e.message?:"خطای نامشخص"}
            finally{busy=false}
        }
    }

    val filePickerLauncher=rememberLauncherForActivityResult(ActivityResultContracts.OpenDocument()){ uri ->
        if(uri!=null){
            if(attachments.size>=4){error="حداکثر ۴ فایل قابل افزودن است."}
            else task{
                if(conversationId==0L){
                    val created=withContext(Dispatchers.IO){api.call("/chats","POST")}
                    conversationId=created.optLong("id")
                }
                val uploaded=withContext(Dispatchers.IO){api.uploadDocument(context,uri,conversationId)}
                attachments=attachments+AttachmentOption(uploaded.optString("id"),uploaded.optString("filename"),uploaded.optLong("size_bytes"))
                notice="فایل به گفتگو پیوست شد."
            }
        }
    }
    suspend fun refreshMe(){
        val obj=withContext(Dispatchers.IO){api.call("/me")}
        plan=obj.optString("plan","free")
        balance=obj.optJSONObject("wallet")?.optDouble("balance",0.0)?:0.0
        val usage=obj.optJSONObject("usage")
        textUsed=usage?.optInt("text_used",0)?:0
        textLimit=usage?.optInt("text_limit",0)?:0
        imageUsed=usage?.optInt("image_used",0)?:0
        imageLimit=usage?.optInt("image_limit",0)?:0
        expiry=obj.optString("expires_at","")
        linked=obj.optBoolean("telegram_linked",false)
    }
    suspend fun refreshModels(){
        val obj=withContext(Dispatchers.IO){api.call("/models")}
        val arr=obj.optJSONArray("models")?:JSONArray()
        models=(0 until arr.length()).mapNotNull { i ->
            arr.optJSONObject(i)?.let { m -> ModelOption(m.optString("id"),m.optString("name"),m.optString("tier"),m.optBoolean("available"),m.optString("required_plan")) }
        }
        if(models.none{it.id==selectedModel&&it.allowed}) selectedModel=models.firstOrNull{it.allowed}?.id.orEmpty()
        val images=obj.optJSONArray("image_models")?:JSONArray()
        imageModels=(0 until images.length()).mapNotNull { i ->
            images.optJSONObject(i)?.let { m -> ModelOption(m.optString("id"),m.optString("name"),"image",m.optBoolean("available"),m.optString("required_plan")) }
        }
        if(imageModels.none{it.id==selectedImageModel&&it.allowed}) selectedImageModel=imageModels.firstOrNull{it.allowed}?.id.orEmpty()
    }
    suspend fun refreshChats(query:String=""){
        val requestId=chatSearchGeneration+1
        chatSearchGeneration=requestId
        val path=if(query.isBlank())"/chats/search?limit=200" else "/chats/search?q="+Uri.encode(query)+"&limit=200"
        val obj=withContext(Dispatchers.IO){api.call(path)}
        val arr=obj.optJSONArray("items")?:JSONArray()
        val result=(0 until arr.length()).mapNotNull{arr.optJSONObject(it)}
        if(requestId==chatSearchGeneration) chats=result
    }
    suspend fun refreshWallet(){
        walletData=withContext(Dispatchers.IO){api.call("/wallet?limit=200")}
        balance=walletData.optDouble("balance",balance)
    }
    suspend fun refreshSettings(){
        preferences=withContext(Dispatchers.IO){api.call("/settings")}
        webSearch=preferences.optBoolean("default_web_search",false)
        deepResearch=preferences.optBoolean("default_deep_research",false)
        thinking=preferences.optBoolean("default_thinking",false)
        voiceLanguage=preferences.optString("voice_language","fa-IR")
    }
    suspend fun loadChat(id:Long){
        conversationId=id
        attachments=emptyList()
        val obj=withContext(Dispatchers.IO){api.call("/chats/$id/messages")}
        val arr=obj.optJSONArray("items")?:JSONArray()
        messages=(0 until arr.length()).mapNotNull{arr.optJSONObject(it)?.let{m->ChatLine(m.optString("role")=="user",m.optString("content"))}}
        val fileList=withContext(Dispatchers.IO){api.call("/chats/$id/files")}
        val fileItems=fileList.optJSONArray("items")?:JSONArray()
        attachments=(0 until fileItems.length()).mapNotNull{index->fileItems.optJSONObject(index)?.let{f->AttachmentOption(f.optString("id"),f.optString("filename"),f.optLong("size_bytes"))}}
    }
    LaunchedEffect(logged){
        if(logged){
            try{refreshMe();if(linked){refreshSettings();refreshModels();refreshChats()}}
            catch(e:Exception){error=e.message?:"ارتباط با سرور برقرار نشد"}
        }
    }

    LaunchedEffect(page,logged,linked){
        if(logged&&linked){
            try{when(page){"history"->refreshChats();"wallet"->refreshWallet();"settings"->refreshSettings()}}
            catch(e:Exception){error=e.message?:"بارگذاری اطلاعات این بخش ناموفق بود"}
        }
    }
    val drawerState= rememberDrawerState(DrawerValue.Closed)
    MaterialTheme(colorScheme=darkColorScheme(primary=Mint,background=Bg,surface=Panel,onSurface=InkText)){
      ModalNavigationDrawer(
        drawerState=drawerState,
        gesturesEnabled=logged&&linked,
        drawerContent={
          if(logged&&linked) ModalDrawerSheet(
            drawerContainerColor=Panel,
            drawerContentColor=InkText,
            drawerTonalElevation=0.dp
          ) {
            DrnDrawerContent(page,chats,
              onNavigate={destination->page=destination;scope.launch{drawerState.close()}},
              onSelectChat={id->scope.launch{drawerState.close();task{loadChat(id);page="chat"}}},
              onNew={scope.launch{drawerState.close();task{val obj=withContext(Dispatchers.IO){api.call("/chats","POST")};conversationId=obj.optLong("id");messages=emptyList();attachments=emptyList();page="chat"}}}
            )
          }
        }
      ) {
        Column(Modifier.fillMaxSize().background(Bg)){
            Header(
                show=logged&&linked,
                onMenu={scope.launch{drawerState.open()}},
                onNew={task{val obj=withContext(Dispatchers.IO){api.call("/chats","POST")};conversationId=obj.optLong("id");messages=emptyList();attachments=emptyList();page="chat"}}
            )
            when{
                !logged->LoginScreen(apiBase,{apiBase=it;api.setBase(it)},pairCode,{pairCode=it.filter(Char::isDigit).take(8)},busy){
                    task{
                        api.setBase(apiBase)
                        val result=withContext(Dispatchers.IO){api.call("/auth/telegram-login","POST",JSONObject().put("code",pairCode),false)}
                        api.saveToken(result.optString("access_token"));logged=true;linked=true
                        refreshMe();refreshSettings();refreshModels();refreshChats();notice="ورود با حساب تلگرام موفق بود."
                    }
                }
                !linked->PairScreen(pairCode,{pairCode=it.filter(Char::isDigit).take(8)},busy){
                    task{
                        withContext(Dispatchers.IO){api.call("/auth/link-telegram","POST",JSONObject().put("code",pairCode))}
                        refreshMe();refreshSettings();refreshModels();refreshChats();notice="حساب تلگرام متصل شد."
                    }
                }
                else->when(page){
                    "account"->AccountScreen(plan,balance,expiry,textUsed,textLimit,imageUsed,imageLimit,{page="plans"},{page="wallet"},{page="settings"}){
                        task{withContext(Dispatchers.IO){api.call("/auth/logout","POST")};api.clearToken();logged=false;linked=false}
                    }
                    "wallet"->WalletScreen(walletData,busy,{task{refreshWallet();refreshMe()}},{page="plans"},{page="account"})
                    "settings"->SettingsHubScreen(preferences,busy,{value->task{withContext(Dispatchers.IO){api.call("/settings","PUT",value)};refreshSettings();notice="تنظیمات ذخیره شد."}},{page="connection"},{page="account"})
                    "connection"->SettingsConnectionScreen(apiBase,{apiBase=it;api.setBase(it)}){
                        task{refreshMe();refreshModels();notice="اتصال به‌روزرسانی شد."}
                    }
                    "plans"->PlansScreen(planItems,busy,invoiceDetails,paymentUrl,invoiceId,
                        onLoad={task{
                            val obj=withContext(Dispatchers.IO){api.call("/subscriptions")}
                            val arr=obj.optJSONArray("plans")?:JSONArray()
                            planItems=(0 until arr.length()).mapNotNull{arr.optJSONObject(it)?.let{p->PlanOption(p.optString("id"),p.optInt("price_toman"),p.optInt("daily_text"),p.optInt("daily_image_generation"),p.optDouble("wallet_grant"))}}
                        }},
                        onBuy={p->task{
                            val obj=withContext(Dispatchers.IO){api.call("/subscriptions/purchase","POST",JSONObject().put("plan",p))}
                            invoiceId=obj.optInt("invoice_id");paymentUrl=obj.optString("payment_url")
                            invoiceDetails="فاکتور #$invoiceId · ${obj.optInt("amount_toman")} تومان\nاعتبار کیف پول: ${obj.optDouble("wallet_grant")} توکن\n${obj.optString("bank_details")}"
                            notice="فاکتور ساخته شد."
                        }},
                        onOpen={if(paymentUrl.isNotBlank())context.startActivity(android.content.Intent(android.content.Intent.ACTION_VIEW,android.net.Uri.parse(paymentUrl)))},
                        onSubmit={task{withContext(Dispatchers.IO){api.call("/payments/$invoiceId/submit","POST")};notice="پرداخت برای بررسی ثبت شد."}}
                    )
                    "history"->HistoryScreen(chats,busy,{task{refreshChats()}},{q->scope.launch{try{refreshChats(q)}catch(e:Exception){error=e.message?:"جستجو ناموفق بود"}}},{id->task{loadChat(id);page="chat"}},{task{val o=withContext(Dispatchers.IO){api.call("/chats","POST")};conversationId=o.optLong("id");messages=emptyList();attachments=emptyList();page="chat"}},{id,p->task{withContext(Dispatchers.IO){api.call("/chats/$id","PATCH",JSONObject().put("pinned",p))};refreshChats()}},{id,f->task{withContext(Dispatchers.IO){api.call("/chats/$id","PATCH",JSONObject().put("folder",f))};refreshChats()}},{id->task{withContext(Dispatchers.IO){api.call("/chats/$id","DELETE")};refreshChats()}})
                    "image"->ImageStudioScreen(imageModels,selectedImageModel,{selectedImageModel=it},imagePrompt,{imagePrompt=it},imageResult,busy){
                        task{
                            val obj=withContext(Dispatchers.IO){api.call("/images/generate","POST",JSONObject().put("prompt",imagePrompt).put("model",selectedImageModel))}
                            imageResult=obj.optString("image");notice="تصویر ساخته شد؛ ${obj.optDouble("wallet_charged")} توکن کسر شد.";refreshMe()
                        }
                    }
                    else->ChatScreen(messages,prompt,{prompt=it},attachments,{filePickerLauncher.launch(arrayOf("text/*","application/pdf","application/json","application/vnd.openxmlformats-officedocument.wordprocessingml.document","application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"))},{item->task{withContext(Dispatchers.IO){api.call("/files/${item.id}","DELETE")};attachments=attachments.filterNot{it.id==item.id}}},models,selectedModel,{selectedModel=it},plan,webSearch,{webSearch=it},deepResearch,{deepResearch=it},thinking,{thinking=it},busy,
                        onSend={val text=prompt.trim().ifBlank{if(attachments.isNotEmpty())"لطفاً فایل پیوست‌شده را تحلیل و خلاصه کن." else ""};if(text.isNotEmpty()&&selectedModel.isNotBlank())task{
                            if(conversationId==0L){val o=withContext(Dispatchers.IO){api.call("/chats","POST")};conversationId=o.optLong("id")}
                            messages=messages+ChatLine(true,text);prompt=""
                            val attachmentIds=JSONArray()
                            attachments.forEach{attachmentIds.put(it.id)}
                            val result=withContext(Dispatchers.IO){api.call("/chat","POST",JSONObject().put("text",text).put("model",selectedModel).put("conversation_id",conversationId).put("web_search",webSearch).put("deep_research",deepResearch).put("thinking",thinking).put("attachments",attachmentIds))}
                            messages=messages+ChatLine(false,result.optString("answer"));attachments=emptyList()
                            for(i in 0 until attachmentIds.length()){
                                val attachmentId=attachmentIds.optString(i)
                                try{withContext(Dispatchers.IO){api.call("/files/"+attachmentId,"DELETE")}}catch(_:Exception){}
                            }
                            notice="هزینه واقعی پاسخ: "+result.optDouble("wallet_charged")+" توکن Drn";refreshMe();refreshChats()
                        }},
                        onVoice={
                            val intent=Intent(RecognizerIntent.ACTION_RECOGNIZE_SPEECH).apply{
                                putExtra(RecognizerIntent.EXTRA_LANGUAGE_MODEL,RecognizerIntent.LANGUAGE_MODEL_FREE_FORM)
                                putExtra(RecognizerIntent.EXTRA_LANGUAGE,voiceLanguage)
                                putExtra(RecognizerIntent.EXTRA_PROMPT,"با Drn AI صحبت کن")
                            }
                            try{voiceLauncher.launch(intent)}catch(_:Exception){error="سرویس تشخیص گفتار روی این دستگاه در دسترس نیست."}
                        }
                    )
                }
            }
            if(error.isNotBlank()||notice.isNotBlank()){
                Surface(Modifier.fillMaxWidth().padding(10.dp),color=Panel2,shape=RoundedCornerShape(13.dp)){
                    Row(Modifier.padding(10.dp),verticalAlignment=Alignment.CenterVertically){
                        Icon(if(error.isNotBlank())Icons.Default.ErrorOutline else Icons.Default.CheckCircle,null,tint=if(error.isNotBlank())Color(0xFFFF9C8D)else Mint)
                        Spacer(Modifier.width(8.dp));Text(error.ifBlank{notice},color=InkText,fontSize=11.sp,modifier=Modifier.weight(1f))
                        IconButton(onClick={error="";notice=""}){Icon(Icons.Default.Close,null,tint=Muted)}
                    }
                }
            }
        }
      }
    }
}

@Composable
private fun DrnDrawerContent(
    page:String,
    chats:List<JSONObject>,
    onNavigate:(String)->Unit,
    onSelectChat:(Long)->Unit,
    onNew:()->Unit
){
    Column(Modifier.fillMaxSize().background(Panel).padding(horizontal=14.dp, vertical=18.dp)){
        Row(verticalAlignment=Alignment.CenterVertically,modifier=Modifier.padding(bottom=18.dp)){
            Box(Modifier.size(42.dp).clip(RoundedCornerShape(13.dp)).background(Brush.linearGradient(listOf(Mint,Color(0xFF168F8A)))),contentAlignment=Alignment.Center){
                Text("D",color=Bg,fontSize=27.sp,fontWeight=FontWeight.Black)
            }
            Spacer(Modifier.width(11.dp))
            Column {
                Text("DRN AI",color=InkText,fontWeight=FontWeight.ExtraBold,letterSpacing=1.8.sp,fontSize=17.sp)
                Text("نسخه شبانه",color=Muted,fontSize=9.sp)
            }
        }
        Button(onClick=onNew,modifier=Modifier.fillMaxWidth().height(48.dp),shape=RoundedCornerShape(14.dp),
            colors=ButtonDefaults.buttonColors(containerColor=Mint,contentColor=Bg)){
            Icon(Icons.Default.Add,null)
            Spacer(Modifier.width(8.dp))
            Text("گفتگوی جدید",fontWeight=FontWeight.Bold)
        }
        Spacer(Modifier.height(12.dp))
        NavigationDrawerItem(
            label={Text("گفتگو",fontSize=14.sp)},
            selected=page=="chat",
            onClick={onNavigate("chat")},
            icon={Icon(Icons.Default.Chat,null)},
            colors=NavigationDrawerItemDefaults.colors(
                selectedContainerColor=Mint.copy(alpha=.14f),
                selectedIconColor=Mint,
                selectedTextColor=InkText,
                unselectedIconColor=Muted,
                unselectedTextColor=InkText
            )
        )
        NavigationDrawerItem(
            label={Text("تاریخچه گفتگوها",fontSize=14.sp)},
            selected=page=="history",
            onClick={onNavigate("history")},
            icon={Icon(Icons.Default.History,null)},
            colors=NavigationDrawerItemDefaults.colors(
                selectedContainerColor=Mint.copy(alpha=.14f),
                selectedIconColor=Mint,
                selectedTextColor=InkText,
                unselectedIconColor=Muted,
                unselectedTextColor=InkText
            )
        )
        NavigationDrawerItem(
            label={Text("استودیو تصویر",fontSize=14.sp)},
            selected=page=="image",
            onClick={onNavigate("image")},
            icon={Icon(Icons.Default.Image,null)},
            colors=NavigationDrawerItemDefaults.colors(
                selectedContainerColor=Mint.copy(alpha=.14f),
                selectedIconColor=Mint,
                selectedTextColor=InkText,
                unselectedIconColor=Muted,
                unselectedTextColor=InkText
            )
        )
        Spacer(Modifier.height(16.dp))
        Text("گفتگوهای اخیر",color=Muted,fontSize=11.sp,fontWeight=FontWeight.SemiBold,modifier=Modifier.padding(horizontal=12.dp,vertical=5.dp))
        if(chats.isEmpty()){
            Text("هنوز گفتگویی ثبت نشده است.",color=Muted,fontSize=12.sp,modifier=Modifier.padding(horizontal=12.dp,vertical=8.dp))
        }else{
            chats.take(7).forEach { chat ->
                TextButton(onClick={onSelectChat(chat.optLong("id"))},modifier=Modifier.fillMaxWidth(),contentPadding=PaddingValues(horizontal=12.dp,vertical=5.dp)){
                    Row(Modifier.fillMaxWidth(),verticalAlignment=Alignment.CenterVertically){
                        Icon(Icons.Default.ChatBubbleOutline,null,tint=Muted,modifier=Modifier.size(17.dp))
                        Spacer(Modifier.width(10.dp))
                        Text(chat.optString("title").ifBlank{"گفتگوی بدون عنوان"},color=InkText,fontSize=12.sp,maxLines=1,modifier=Modifier.weight(1f))
                    }
                }
            }
        }
        Spacer(Modifier.weight(1f))
        HorizontalDivider(color=Hairline)
        NavigationDrawerItem(
            label={Text("کیف پول",fontSize=14.sp)},
            selected=page=="wallet",
            onClick={onNavigate("wallet")},
            icon={Icon(Icons.Default.AccountBalanceWallet,null)},
            colors=NavigationDrawerItemDefaults.colors(selectedContainerColor=Mint.copy(alpha=.14f),selectedIconColor=Mint,selectedTextColor=InkText,unselectedIconColor=Muted,unselectedTextColor=InkText)
        )
        NavigationDrawerItem(
            label={Text("حساب کاربری",fontSize=14.sp)},
            selected=page=="account"||page=="plans",
            onClick={onNavigate("account")},
            icon={Icon(Icons.Default.AccountCircle,null)},
            colors=NavigationDrawerItemDefaults.colors(
                selectedContainerColor=Mint.copy(alpha=.14f),
                selectedIconColor=Mint,
                selectedTextColor=InkText,
                unselectedIconColor=Muted,
                unselectedTextColor=InkText
            )
        )
        NavigationDrawerItem(
            label={Text("تنظیمات",fontSize=14.sp)},
            selected=page=="settings"||page=="connection",
            onClick={onNavigate("settings")},
            icon={Icon(Icons.Default.Settings,null)},
            colors=NavigationDrawerItemDefaults.colors(
                selectedContainerColor=Mint.copy(alpha=.14f),
                selectedIconColor=Mint,
                selectedTextColor=InkText,
                unselectedIconColor=Muted,
                unselectedTextColor=InkText
            )
        )
        Text("Drn AI · 3.8.5",color=Muted,fontSize=10.sp,modifier=Modifier.align(Alignment.CenterHorizontally).padding(top=8.dp))
    }
}

@Composable
private fun SettingsHubScreen(preferences:JSONObject,busy:Boolean,onSave:(JSONObject)->Unit,onConnection:()->Unit,onBack:()->Unit){
    var instructions by remember(preferences.toString()){mutableStateOf(preferences.optString("custom_instructions"))}
    var style by remember(preferences.toString()){mutableStateOf(preferences.optString("response_style","balanced"))}
    var language by remember(preferences.toString()){mutableStateOf(preferences.optString("response_language","auto"))}
    var styleMenu by remember{mutableStateOf(false)}
    var languageMenu by remember{mutableStateOf(false)}
    var voiceMenu by remember{mutableStateOf(false)}
    var voiceLanguage by remember(preferences.toString()){mutableStateOf(preferences.optString("voice_language","fa-IR"))}
    var defaultWeb by remember(preferences.toString()){mutableStateOf(preferences.optBoolean("default_web_search",false))}
    var defaultResearch by remember(preferences.toString()){mutableStateOf(preferences.optBoolean("default_deep_research",false))}
    var defaultThinking by remember(preferences.toString()){mutableStateOf(preferences.optBoolean("default_thinking",false))}
    val styleLabels=mapOf("balanced" to "متعادل","concise" to "مختصر و مستقیم","detailed" to "مفصل و مرحله‌ای","professional" to "حرفه‌ای","creative" to "خلاقانه")
    val languageLabels=mapOf("auto" to "خودکار؛ مطابق زبان کاربر","fa" to "فارسی","en" to "انگلیسی")
    Column(Modifier.fillMaxSize().verticalScroll(rememberScrollState()).padding(18.dp)){
        Row(verticalAlignment=Alignment.CenterVertically){IconButton(onClick=onBack){Icon(Icons.Default.ArrowBack,null,tint=InkText)};Text("تنظیمات",color=InkText,fontSize=23.sp,fontWeight=FontWeight.Bold)}
        Text("شخصی‌سازی رفتار و پاسخ‌های Drn AI",color=Muted,fontSize=12.sp,modifier=Modifier.padding(start=8.dp,bottom=16.dp))
        Text("شخصی‌سازی",color=Mint,fontSize=14.sp,fontWeight=FontWeight.Bold)
        Text("دستورالعمل‌های اختصاصی",color=InkText,fontSize=12.sp,modifier=Modifier.padding(top=12.dp,bottom=6.dp))
        OutlinedTextField(value=instructions,onValueChange={instructions=it.take(3000)},modifier=Modifier.fillMaxWidth(),minLines=4,maxLines=7,placeholder={Text("مثلاً: پاسخ‌ها را فارسی، دقیق و همراه مثال بنویس.")},supportingText={Text(instructions.length.toString()+"/3000 نویسه")})
        Text("سبک پاسخ",color=InkText,fontSize=12.sp,modifier=Modifier.padding(top=14.dp))
        Box { TextButton(onClick={styleMenu=true}){Text(styleLabels[style]?:style,color=Mint);Icon(Icons.Default.ExpandMore,null,tint=Mint)};DropdownMenu(styleMenu,{styleMenu=false}){styleLabels.forEach{(key,value)->DropdownMenuItem(text={Text(value)},onClick={style=key;styleMenu=false})}} }
        Text("زبان پاسخ",color=InkText,fontSize=12.sp,modifier=Modifier.padding(top=8.dp))
        Box { TextButton(onClick={languageMenu=true}){Text(languageLabels[language]?:language,color=Mint);Icon(Icons.Default.ExpandMore,null,tint=Mint)};DropdownMenu(languageMenu,{languageMenu=false}){languageLabels.forEach{(key,value)->DropdownMenuItem(text={Text(value)},onClick={language=key;languageMenu=false})}} }
        Text("زبان ورودی صوتی",color=InkText,fontSize=12.sp,modifier=Modifier.padding(top=8.dp))
        Box { TextButton(onClick={voiceMenu=true}){Text(if(voiceLanguage=="en-US")"English (US)" else "فارسی",color=Mint);Icon(Icons.Default.ExpandMore,null,tint=Mint)};DropdownMenu(voiceMenu,{voiceMenu=false}){DropdownMenuItem(text={Text("فارسی")},onClick={voiceLanguage="fa-IR";voiceMenu=false});DropdownMenuItem(text={Text("English (US)")},onClick={voiceLanguage="en-US";voiceMenu=false})} }
        Spacer(Modifier.height(10.dp));Text("پیش‌فرض‌های گفتگو",color=Mint,fontSize=14.sp,fontWeight=FontWeight.Bold)
        Row(verticalAlignment=Alignment.CenterVertically,modifier=Modifier.fillMaxWidth()){Text("وب‌سرچ در گفتگوی جدید",color=InkText,fontSize=12.sp,modifier=Modifier.weight(1f));Switch(checked=defaultWeb,onCheckedChange={defaultWeb=it})}
        Row(verticalAlignment=Alignment.CenterVertically,modifier=Modifier.fillMaxWidth()){Text("Deep Research",color=InkText,fontSize=12.sp,modifier=Modifier.weight(1f));Switch(checked=defaultResearch,onCheckedChange={defaultResearch=it})}
        Row(verticalAlignment=Alignment.CenterVertically,modifier=Modifier.fillMaxWidth()){Text("Thinking",color=InkText,fontSize=12.sp,modifier=Modifier.weight(1f));Switch(checked=defaultThinking,onCheckedChange={defaultThinking=it})}
        Text("گزینه‌های پیش‌فرض بر اساس سطح اشتراک فعال هستند؛ در صورت نداشتن دسترسی، سرور درخواست را رد می‌کند.",color=Muted,fontSize=10.sp,lineHeight=16.sp)
        Spacer(Modifier.height(14.dp))
        PrimaryButton("ذخیره تنظیمات",busy,{onSave(JSONObject().put("custom_instructions",instructions).put("response_style",style).put("response_language",language).put("voice_language",voiceLanguage).put("default_web_search",defaultWeb).put("default_deep_research",defaultResearch).put("default_thinking",defaultThinking))})
        Spacer(Modifier.height(22.dp));HorizontalDivider(color=Hairline);Spacer(Modifier.height(14.dp))
        Surface(Modifier.fillMaxWidth().clickable(onClick=onConnection),color=Panel,shape=RoundedCornerShape(16.dp),border=BorderStroke(1.dp,Hairline)){
            Row(Modifier.padding(16.dp),verticalAlignment=Alignment.CenterVertically){Icon(Icons.Default.Wifi,null,tint=Mint,modifier=Modifier.size(24.dp));Spacer(Modifier.width(14.dp));Column(Modifier.weight(1f)){Text("اتصال و شبکه",color=InkText,fontWeight=FontWeight.SemiBold);Text("نشانی Backend و آزمایش اتصال",color=Muted,fontSize=11.sp)};Icon(Icons.Default.ChevronRight,null,tint=Muted)}
        }
        Text("این ترجیحات در حساب ذخیره می‌شوند و برای گفتگوهای بعدی اعمال خواهند شد.",color=Muted,fontSize=11.sp,lineHeight=18.sp,modifier=Modifier.padding(top=14.dp))
        Text("Drn AI Android 3.8.5",color=Muted,fontSize=10.sp,modifier=Modifier.padding(top=14.dp))
    }
}

@Composable
private fun WalletScreen(data:JSONObject,busy:Boolean,onRefresh:()->Unit,onPlans:()->Unit,onBack:()->Unit){
    val transactions=data.optJSONArray("transactions")?:JSONArray()
    val invoices=data.optJSONArray("invoices")?:JSONArray()
    val balance=data.optDouble("balance",0.0)
    val purchased=data.optDouble("purchased",0.0)
    val spent=data.optDouble("spent",0.0)
    val statusLabels=mapOf("awaiting_payment" to "در انتظار پرداخت","awaiting_reference" to "در انتظار اطلاعات پرداخت","review" to "در حال بررسی","approved" to "تأیید و شارژ شده","rejected" to "رد شده","expired" to "منقضی","cancelled" to "لغو شده")
    Column(Modifier.fillMaxSize().verticalScroll(rememberScrollState()).padding(16.dp)){
        Row(verticalAlignment=Alignment.CenterVertically){IconButton(onClick=onBack){Icon(Icons.Default.ArrowBack,null,tint=InkText)};Text("کیف پول Drn",color=InkText,fontSize=23.sp,fontWeight=FontWeight.Bold);Spacer(Modifier.weight(1f));IconButton(onClick=onRefresh,enabled=!busy){Icon(Icons.Default.Refresh,null,tint=Mint)}}
        Surface(Modifier.fillMaxWidth(),color=Panel,shape=RoundedCornerShape(18.dp),border=BorderStroke(1.dp,Hairline)){
            Column(Modifier.padding(18.dp)){Text("موجودی قابل‌استفاده",color=Muted,fontSize=12.sp);Text(balance.toString()+" توکن Drn",color=Mint,fontSize=28.sp,fontWeight=FontWeight.Bold,modifier=Modifier.padding(vertical=8.dp));Text("نرخ هر توکن: "+data.optLong("token_price_rial")+" ریال",color=Muted,fontSize=11.sp)}
        }
        Spacer(Modifier.height(9.dp));InfoCard("مجموع خرید",purchased.toString()+" توکن","اعتبار خریداری‌شده")
        Spacer(Modifier.height(9.dp));InfoCard("مجموع مصرف",spent.toString()+" توکن","هزینه استفاده از مدل‌های پولی")
        if(data.optInt("pending_reconciliations")>0)Text("موارد نیازمند بررسی مالی: "+data.optInt("pending_reconciliations"),color=Color(0xFFFFC078),fontSize=12.sp,modifier=Modifier.padding(vertical=10.dp))
        Spacer(Modifier.height(12.dp));PrimaryButton("خرید یا تمدید اشتراک",busy,onPlans)
        Text("اعتبار کیف پول طبق سازوکار ربات با خرید اشتراک اضافه می‌شود؛ هزینه مدل‌های پولی جداگانه از همین موجودی کسر می‌شود.",color=Muted,fontSize=11.sp,lineHeight=18.sp,modifier=Modifier.padding(vertical=12.dp))
        Text("تراکنش‌های کیف پول",color=InkText,fontSize=16.sp,fontWeight=FontWeight.Bold,modifier=Modifier.padding(vertical=8.dp))
        if(transactions.length()==0)Text("هنوز تراکنشی ثبت نشده است.",color=Muted,fontSize=12.sp,modifier=Modifier.padding(vertical=12.dp))
        for(i in 0 until transactions.length()){
            val tx=transactions.optJSONObject(i)?:continue
            val delta=tx.optDouble("delta")
            val positive=delta>=0
            Surface(Modifier.fillMaxWidth().padding(bottom=7.dp),color=Panel,shape=RoundedCornerShape(13.dp),border=BorderStroke(1.dp,Hairline)){
                Row(Modifier.padding(12.dp),verticalAlignment=Alignment.CenterVertically){
                    Icon(if(positive)Icons.Default.ArrowDownward else Icons.Default.ArrowUpward,null,tint=if(positive)Mint else Color(0xFFFF9C8D))
                    Spacer(Modifier.width(10.dp))
                    Column(Modifier.weight(1f)){Text(tx.optString("description").ifBlank{tx.optString("kind")},color=InkText,fontSize=12.sp,maxLines=2);Text(tx.optString("created_at").take(16).replace('T',' '),color=Muted,fontSize=9.sp)}
                    Text((if(positive)"+" else "")+delta.toString(),color=if(positive)Mint else Color(0xFFFF9C8D),fontWeight=FontWeight.Bold,fontSize=13.sp)
                }
            }
        }
        if(invoices.length()>0){
            Text("فاکتورهای اخیر",color=InkText,fontSize=16.sp,fontWeight=FontWeight.Bold,modifier=Modifier.padding(vertical=10.dp))
            for(i in 0 until invoices.length()){
                val inv=invoices.optJSONObject(i)?:continue
                Surface(Modifier.fillMaxWidth().padding(bottom=7.dp),color=Panel,shape=RoundedCornerShape(12.dp)){
                    Column(Modifier.padding(12.dp)){Text("فاکتور #"+inv.optInt("id")+" · "+planLabel(inv.optString("plan")),color=InkText,fontSize=12.sp);Text(inv.optInt("amount_rial").toString()+" ریال · "+(statusLabels[inv.optString("status")]?:inv.optString("status")),color=Muted,fontSize=11.sp,modifier=Modifier.padding(top=4.dp))}
                }
            }
        }
    }
}

@Composable private fun Header(show:Boolean,onMenu:()->Unit,onNew:()->Unit){
    Row(Modifier.fillMaxWidth().padding(horizontal=12.dp,vertical=7.dp),verticalAlignment=Alignment.CenterVertically){
        IconButton(onClick=onMenu,enabled=show){Icon(Icons.Default.Menu,null,tint=InkText)}
        Box(Modifier.size(34.dp).clip(RoundedCornerShape(11.dp)).background(Brush.linearGradient(listOf(Mint,Color(0xFF168F8A)))),contentAlignment=Alignment.Center){Text("D",color=Bg,fontSize=22.sp,fontWeight=FontWeight.Black)}
        Spacer(Modifier.width(10.dp))
        Column(Modifier.weight(1f)){Text("DRN AI",color=InkText,fontWeight=FontWeight.ExtraBold,letterSpacing=1.6.sp);Text("نسخه شبانه",color=Muted,fontSize=8.sp)}
        if(show) IconButton(onClick=onNew){Icon(Icons.Default.Add,null,tint=Mint)}
    }
}
@Composable private fun BrandMark(){
    Box(Modifier.size(64.dp).clip(RoundedCornerShape(21.dp)).background(Brush.linearGradient(listOf(Mint,Color(0xFF4F9CB0)))),contentAlignment=Alignment.Center){Text("D",fontSize=38.sp,color=Bg,fontWeight=FontWeight.Black)}
}
@Composable private fun LabelText(value:String){Text(value,color=Muted,fontSize=12.sp,modifier=Modifier.padding(bottom=6.dp))}
@Composable private fun InputField(value:String,onChange:(String)->Unit,hint:String,keyboard:KeyboardType){
    Surface(Modifier.fillMaxWidth(),color=Panel,shape=RoundedCornerShape(13.dp),border=BorderStroke(1.dp,Hairline)){
        CompositionLocalProvider(LocalLayoutDirection provides LayoutDirection.Ltr){
            BasicTextField(value,onChange,Modifier.fillMaxWidth().padding(14.dp),textStyle=androidx.compose.ui.text.TextStyle(color=InkText,fontSize=14.sp),
                keyboardOptions=KeyboardOptions(keyboardType=keyboard),decorationBox={inner->Box{if(value.isEmpty())Text(hint,color=Muted);inner()}})
        }
    }
}
@Composable private fun PrimaryButton(label:String,busy:Boolean,onClick:()->Unit,enabled:Boolean=true){
    Button(onClick=onClick,enabled=enabled&&!busy,modifier=Modifier.fillMaxWidth().height(48.dp),colors=ButtonDefaults.buttonColors(containerColor=Mint,contentColor=Bg),shape=RoundedCornerShape(14.dp)){
        if(busy)CircularProgressIndicator(Modifier.size(18.dp),color=Bg,strokeWidth=2.dp)else Text(label,fontWeight=FontWeight.Bold)
    }
}
@Composable private fun LoginScreen(base:String,onBase:(String)->Unit,code:String,onCode:(String)->Unit,busy:Boolean,onLogin:()->Unit){
    Column(Modifier.fillMaxSize().verticalScroll(rememberScrollState()).padding(22.dp),verticalArrangement=Arrangement.Center){
        BrandMark();Spacer(Modifier.height(20.dp));Text("ورود با تلگرام",color=InkText,fontSize=25.sp,fontWeight=FontWeight.Bold)
        Text("بدون شماره تلفن و پیامک؛ ورود مستقیم با حساب ربات Drn AI",color=Muted,fontSize=13.sp,modifier=Modifier.padding(vertical=12.dp))
        LabelText("آدرس سرور API");InputField(base,onBase,"http://127.0.0.1:8765",KeyboardType.Uri)
        Spacer(Modifier.height(16.dp))
        Text("۱. ربات Drn AI را در تلگرام باز کنید.\n۲. دستور /app_pair را ارسال کنید.\n۳. کد ۸ رقمی دریافتی را در کادر زیر وارد کنید.\n\nکد فقط ۵ دقیقه اعتبار دارد و پس از یک‌بار استفاده باطل می‌شود.",color=Muted,fontSize=13.sp,lineHeight=22.sp)
        Spacer(Modifier.height(16.dp));LabelText("کد ورود ۸ رقمی تلگرام");InputField(code,onCode,"12345678",KeyboardType.Number)
        Spacer(Modifier.height(16.dp));PrimaryButton("ورود به حساب تلگرام",busy,onLogin,code.length==8)
    }
}
@Composable private fun PairScreen(code:String,onCode:(String)->Unit,busy:Boolean,onLink:()->Unit){
    Column(Modifier.fillMaxSize().padding(24.dp),verticalArrangement=Arrangement.Center){
        BrandMark();Spacer(Modifier.height(22.dp));Text("اتصال حساب تلگرام",color=InkText,fontSize=24.sp,fontWeight=FontWeight.Bold)
        Text("در ربات Drn AI دستور /app_pair را اجرا کن و کد ۸ رقمی را اینجا وارد کن. کد ۵ دقیقه اعتبار دارد.",color=Muted,fontSize=14.sp,lineHeight=22.sp,modifier=Modifier.padding(vertical=16.dp))
        InputField(code,onCode,"12345678",KeyboardType.Number);Spacer(Modifier.height(16.dp));PrimaryButton("اتصال حساب",busy,onLink,code.length==8)
    }
}
@Composable private fun ChatScreen(messages:List<ChatLine>,prompt:String,onPrompt:(String)->Unit,attachments:List<AttachmentOption>,onAttach:()->Unit,onRemoveAttachment:(AttachmentOption)->Unit,models:List<ModelOption>,selected:String,onModel:(String)->Unit,plan:String,
    web:Boolean,onWeb:(Boolean)->Unit,research:Boolean,onResearch:(Boolean)->Unit,thinking:Boolean,onThinking:(Boolean)->Unit,busy:Boolean,
    onSend:()->Unit,onVoice:()->Unit){
    var menu by remember{mutableStateOf(false)}
    val clipboard=LocalClipboardManager.current
    val canSend=prompt.isNotBlank()||attachments.isNotEmpty()
    Column(Modifier.fillMaxSize().padding(horizontal=16.dp)){
        Row(Modifier.fillMaxWidth().padding(top=7.dp,bottom=12.dp),verticalAlignment=Alignment.CenterVertically){
            Column(Modifier.weight(1f)){
                Text("گفت‌وگوی هوشمند",color=Muted,fontSize=11.sp)
                Text("فضای گفتگو",color=InkText,fontSize=20.sp,fontWeight=FontWeight.Bold)
            }
            Box {
                Surface(onClick={menu=true},color=Panel,shape=RoundedCornerShape(13.dp),border=BorderStroke(1.dp,Hairline)){
                    Row(Modifier.padding(horizontal=12.dp,vertical=9.dp),verticalAlignment=Alignment.CenterVertically){
                        Icon(Icons.Default.AutoAwesome,null,tint=Mint,modifier=Modifier.size(16.dp))
                        Spacer(Modifier.width(7.dp))
                        Text(models.firstOrNull{it.id==selected}?.name?:"انتخاب مدل",color=InkText,fontSize=12.sp,maxLines=1)
                        Spacer(Modifier.width(5.dp))
                        Icon(Icons.Default.ExpandMore,null,tint=Muted)
                    }
                }
                DropdownMenu(expanded=menu,onDismissRequest={menu=false}){
                    models.forEach{m->
                        DropdownMenuItem(
                            text={Column{Text(m.name,color=InkText);if(!m.allowed)Text("نیازمند پلن ${planLabel(m.required)}",color=Muted,fontSize=10.sp)}},
                            onClick={onModel(m.id);menu=false},enabled=m.allowed,
                            leadingIcon={Icon(if(m.allowed)Icons.Default.CheckCircleOutline else Icons.Default.Lock,null,tint=if(m.allowed)Mint else Muted)}
                        )
                    }
                }
            }
        }
        if(messages.isEmpty()){
            Column(Modifier.weight(1f).fillMaxWidth(),verticalArrangement=Arrangement.Center,horizontalAlignment=Alignment.CenterHorizontally){
                BrandMark()
                Spacer(Modifier.height(20.dp))
                Text("از کجا شروع کنیم؟",color=InkText,fontSize=24.sp,fontWeight=FontWeight.Bold)
                Text("هر چیزی در ذهن داری، اینجا بنویس.",color=Muted,fontSize=13.sp,modifier=Modifier.padding(top=7.dp,bottom=22.dp))
                listOf("یک موضوع را برایم توضیح بده","برایم ایده‌های تازه پیدا کن","متن من را بهتر و حرفه‌ای‌تر کن").forEach{suggestion->
                    Surface(Modifier.fillMaxWidth().padding(vertical=4.dp).clickable{onPrompt(suggestion)},color=Panel,shape=RoundedCornerShape(14.dp),border=BorderStroke(1.dp,Hairline)){
                        Row(Modifier.padding(horizontal=14.dp,vertical=13.dp),verticalAlignment=Alignment.CenterVertically){
                            Icon(Icons.Default.AutoAwesome,null,tint=Mint,modifier=Modifier.size(17.dp))
                            Spacer(Modifier.width(10.dp))
                            Text(suggestion,color=InkText,fontSize=12.sp,modifier=Modifier.weight(1f))
                            Icon(Icons.Default.ArrowOutward,null,tint=Muted,modifier=Modifier.size(15.dp))
                        }
                    }
                }
            }
        }else{
            LazyColumn(Modifier.weight(1f).fillMaxWidth(),verticalArrangement=Arrangement.spacedBy(17.dp),contentPadding=PaddingValues(top=8.dp,bottom=14.dp)){
                items(messages){line->
                    if(line.user){
                        Row(Modifier.fillMaxWidth(),horizontalArrangement=Arrangement.Start){
                            Surface(color=Panel2,shape=RoundedCornerShape(topStart=18.dp,topEnd=5.dp,bottomStart=18.dp,bottomEnd=18.dp),border=BorderStroke(1.dp,Hairline),modifier=Modifier.widthIn(max=320.dp)){
                                Text(line.text,color=InkText,fontSize=14.sp,lineHeight=23.sp,modifier=Modifier.padding(horizontal=15.dp,vertical=12.dp))
                            }
                        }
                    }else{
                        Row(Modifier.fillMaxWidth(),verticalAlignment=Alignment.Top){
                            Box(Modifier.size(27.dp).clip(RoundedCornerShape(9.dp)).background(Panel2),contentAlignment=Alignment.Center){Text("D",color=Mint,fontWeight=FontWeight.Black,fontSize=16.sp)}
                            Spacer(Modifier.width(10.dp))
                            Column(Modifier.weight(1f)){
                                Text("Drn AI",color=Mint,fontWeight=FontWeight.SemiBold,fontSize=12.sp,modifier=Modifier.padding(bottom=5.dp))
                                Text(line.text,color=InkText,fontSize=14.sp,lineHeight=23.sp)
                                TextButton(onClick={clipboard.setText(AnnotatedString(line.text))},contentPadding=PaddingValues(horizontal=5.dp,vertical=0.dp)){
                                    Icon(Icons.Default.ContentCopy,null,tint=Muted,modifier=Modifier.size(14.dp));Spacer(Modifier.width(4.dp));Text("کپی پاسخ",color=Muted,fontSize=10.sp)
                                }
                            }
                        }
                    }
                }
            }
        }
        if(plan in listOf("plus","pro","max")){
            Row(Modifier.fillMaxWidth().horizontalScroll(rememberScrollState()).padding(bottom=4.dp),horizontalArrangement=Arrangement.spacedBy(6.dp)){
                FilterChip(selected=web,onClick={onWeb(!web)},label={Text("وب‌سرچ")},leadingIcon={Icon(Icons.Default.Language,null,modifier=Modifier.size(16.dp))})
                if(plan in listOf("pro","max")){
                    FilterChip(selected=research,onClick={onResearch(!research)},label={Text("پژوهش عمیق")})
                    FilterChip(selected=thinking,onClick={onThinking(!thinking)},label={Text("تفکر")})
                }
            }
        }
        Surface(Modifier.fillMaxWidth().padding(top=7.dp,bottom=10.dp),color=Panel,shape=RoundedCornerShape(23.dp),border=BorderStroke(1.dp,Hairline)){
            Column(Modifier.padding(start=12.dp,end=9.dp,top=10.dp,bottom=7.dp)){
                BasicTextField(prompt,onPrompt,Modifier.fillMaxWidth().defaultMinSize(minHeight=48.dp).padding(horizontal=4.dp,vertical=5.dp),
                    textStyle=androidx.compose.ui.text.TextStyle(color=InkText,fontSize=14.sp,lineHeight=22.sp),
                    decorationBox={inner->Box{if(prompt.isEmpty())Text("پیامت را بنویس یا فایل پیوست کن...",color=Muted);inner()}})
                if(attachments.isNotEmpty()){
                    Column(Modifier.fillMaxWidth().padding(top=5.dp,bottom=5.dp),verticalArrangement=Arrangement.spacedBy(5.dp)){
                        attachments.forEach{item->
                            Surface(color=Panel2,shape=RoundedCornerShape(10.dp),border=BorderStroke(1.dp,Hairline)){
                                Row(Modifier.fillMaxWidth().padding(horizontal=9.dp,vertical=6.dp),verticalAlignment=Alignment.CenterVertically){
                                    Icon(Icons.Default.AttachFile,null,tint=Mint,modifier=Modifier.size(16.dp))
                                    Spacer(Modifier.width(7.dp))
                                    Text(item.filename,color=InkText,fontSize=11.sp,maxLines=1,modifier=Modifier.weight(1f))
                                    Text((item.sizeBytes/1024).coerceAtLeast(1).toString()+" کیلوبایت",color=Muted,fontSize=9.sp)
                                    IconButton(onClick={onRemoveAttachment(item)},modifier=Modifier.size(26.dp)){Icon(Icons.Default.Close,null,tint=Muted,modifier=Modifier.size(15.dp))}
                                }
                            }
                        }
                    }
                }
                Row(verticalAlignment=Alignment.CenterVertically){
                    TextButton(onClick=onAttach,enabled=!busy&&attachments.size<4,contentPadding=PaddingValues(horizontal=4.dp,vertical=0.dp)){Icon(Icons.Default.AttachFile,null,tint=if(attachments.size<4)Muted else Hairline,modifier=Modifier.size(17.dp));Spacer(Modifier.width(4.dp));Text("افزودن فایل",color=Muted,fontSize=10.sp)}
                    Text("TXT · PDF · Word · Excel",color=Muted,fontSize=8.sp,maxLines=1)
                    IconButton(onClick=onVoice){Icon(Icons.Default.Mic,null,tint=Muted)}
                    Spacer(Modifier.weight(1f))
                    Text(if(busy)"در حال پردازش" else "ارسال",color=Muted,fontSize=10.sp,modifier=Modifier.padding(end=7.dp))
                    IconButton(onClick=onSend,enabled=canSend&&!busy,modifier=Modifier.size(39.dp).clip(CircleShape).background(if(canSend&&!busy)Mint else Panel2)){
                        if(busy)CircularProgressIndicator(Modifier.size(18.dp),color=Mint,strokeWidth=2.dp)
                        else Icon(Icons.Default.ArrowUpward,null,tint=if(canSend)Bg else Muted)
                    }
                }
            }
        }
    }
}
@Composable private fun AccountScreen(plan:String,balance:Double,expiry:String,textUsed:Int,textLimit:Int,imageUsed:Int,imageLimit:Int,onPlans:()->Unit,onWallet:()->Unit,onSettings:()->Unit,onLogout:()->Unit){
    Column(Modifier.fillMaxSize().verticalScroll(rememberScrollState()).padding(18.dp)){
        Text("حساب کاربری",color=InkText,fontSize=23.sp,fontWeight=FontWeight.Bold);Spacer(Modifier.height(12.dp))
        InfoCard("پلن فعال",planLabel(plan),"اعتبار تا: ${expiry.take(10).ifBlank{"—"}}")
        Spacer(Modifier.height(9.dp));InfoCard("مصرف پیام امروز","$textUsed از $textLimit","سهمیه روزانه گفت‌وگوی متنی")
        Spacer(Modifier.height(9.dp));InfoCard("مصرف تصویر امروز","$imageUsed از $imageLimit","سهمیه روزانه تولید تصویر")
        Spacer(Modifier.height(9.dp));InfoCard("کیف پول Drn","${"%.1f".format(balance)} توکن","هزینه مدل‌های پولی جداگانه از کیف پول کسر می‌شود.")
        Spacer(Modifier.height(18.dp));PrimaryButton("کیف پول و تراکنش‌ها",false,onWallet);Spacer(Modifier.height(8.dp));PrimaryButton("مشاهده اشتراک‌ها",false,onPlans);Spacer(Modifier.height(8.dp));PrimaryButton("تنظیمات",false,onSettings);Spacer(Modifier.height(8.dp));PrimaryButton("خروج از حساب",false,onLogout)
    }
}
@Composable private fun InfoCard(title:String,value:String,note:String){
    Surface(Modifier.fillMaxWidth(),color=Panel,shape=RoundedCornerShape(16.dp),border=BorderStroke(1.dp,Hairline)){
        Column(Modifier.padding(14.dp)){Text(title,color=Muted,fontSize=11.sp);Text(value,color=InkText,fontSize=19.sp,fontWeight=FontWeight.Bold,modifier=Modifier.padding(vertical=5.dp));Text(note,color=Muted,fontSize=11.sp)}
    }
}
@Composable private fun SettingsConnectionScreen(base:String,onBase:(String)->Unit,onRefresh:()->Unit){
    Column(Modifier.fillMaxSize().padding(18.dp)){
        Text("تنظیمات اتصال",color=InkText,fontSize=23.sp,fontWeight=FontWeight.Bold);Spacer(Modifier.height(14.dp))
        LabelText("آدرس HTTPS سرور Drn AI");InputField(base,onBase,"https://your-api-domain.com",KeyboardType.Uri)
        Text("این آدرس باید به API متصل به همان دیتابیس ربات اشاره کند. کلیدهای API مدل‌ها داخل اپ ذخیره نمی‌شوند.",color=Muted,fontSize=12.sp,lineHeight=20.sp,modifier=Modifier.padding(vertical=12.dp))
        PrimaryButton("آزمایش و به‌روزرسانی اتصال",false,onRefresh)
    }
}
@Composable private fun PlansScreen(items:List<PlanOption>,busy:Boolean,invoice:String,paymentUrl:String,invoiceId:Int,onLoad:()->Unit,onBuy:(String)->Unit,onOpen:()->Unit,onSubmit:()->Unit){
    LaunchedEffect(Unit){onLoad()}
    Column(Modifier.fillMaxSize().verticalScroll(rememberScrollState()).padding(15.dp)){
        Text("اشتراک‌های Drn AI",color=InkText,fontSize=23.sp,fontWeight=FontWeight.Bold)
        Text("پلن مناسب استفاده‌ات را انتخاب کن.",color=Muted,fontSize=12.sp,modifier=Modifier.padding(top=5.dp,bottom=12.dp))
        items.forEach{p->Surface(Modifier.fillMaxWidth().padding(bottom=9.dp),color=Panel,shape=RoundedCornerShape(16.dp),border=BorderStroke(1.dp,if(p.id=="pro")Mint.copy(alpha=.45f)else Hairline)){
            Column(Modifier.padding(14.dp)){
                Row(verticalAlignment=Alignment.CenterVertically){Text(planLabel(p.id),color=Mint,fontWeight=FontWeight.Bold);Spacer(Modifier.weight(1f));Text(if(p.price==0)"رایگان" else "${p.price} تومان",color=InkText,fontWeight=FontWeight.Bold)}
                Text("${p.textLimit} پیام روزانه · ${p.imageLimit} تصویر · ${p.grant} توکن Drn",color=Muted,fontSize=11.sp,modifier=Modifier.padding(vertical=8.dp))
                if(p.id!="free")TextButton(onClick={onBuy(p.id)},enabled=!busy){Text("خرید اشتراک",color=Mint)}
            }
        }}
        if(invoice.isNotBlank()){
            Surface(Modifier.fillMaxWidth().padding(top=8.dp),color=Panel2,shape=RoundedCornerShape(16.dp)){
                Column(Modifier.padding(14.dp)){Text(invoice,color=InkText,fontSize=12.sp,lineHeight=20.sp)
                    if(paymentUrl.isNotBlank())TextButton(onClick=onOpen){Text("باز کردن درگاه پرداخت",color=Mint)}
                    if(invoiceId>0)PrimaryButton("ثبت پرداخت برای بررسی",busy,onSubmit)
                }
            }
        }
    }
}
@Composable private fun HistoryScreen(chats:List<JSONObject>,busy:Boolean,onRefresh:()->Unit,onSearch:(String)->Unit,onSelect:(Long)->Unit,onNew:()->Unit,onPin:(Long,Boolean)->Unit,onFolder:(Long,String)->Unit,onDelete:(Long)->Unit){
    var query by remember{mutableStateOf("")}
    var folderTarget by remember{mutableStateOf(0L)}
    var folderName by remember{mutableStateOf("")}
    var selectedFolder by remember{mutableStateOf("")}
    var pinnedOnly by remember{mutableStateOf(false)}
    var deleteTarget by remember{mutableStateOf(0L)}
    LaunchedEffect(query){delay(300);onSearch(query)}
    val folders=chats.map{it.optString("folder")}.filter{it.isNotBlank()}.distinct().sorted()
    val filtered=chats.filter{(selectedFolder.isBlank()||it.optString("folder")==selectedFolder)&&(!pinnedOnly||it.optBoolean("pinned"))}
    Column(Modifier.fillMaxSize().padding(horizontal=16.dp,vertical=10.dp)){
        Row(verticalAlignment=Alignment.CenterVertically){
            Column(Modifier.weight(1f)){Text("کتابخانه گفتگو",color=Muted,fontSize=11.sp);Text("تاریخچه",color=InkText,fontSize=23.sp,fontWeight=FontWeight.Bold)}
            IconButton(onClick=onRefresh,enabled=!busy){Icon(Icons.Default.Refresh,null,tint=Mint)}
            IconButton(onClick=onNew){Icon(Icons.Default.Add,null,tint=Mint)}
        }
        Spacer(Modifier.height(13.dp))
        Surface(Modifier.fillMaxWidth(),color=Panel,shape=RoundedCornerShape(14.dp),border=BorderStroke(1.dp,Hairline)){
            Row(Modifier.padding(horizontal=13.dp,vertical=11.dp),verticalAlignment=Alignment.CenterVertically){
                Icon(Icons.Default.Search,null,tint=Muted)
                Spacer(Modifier.width(9.dp))
                BasicTextField(query,{query=it},Modifier.weight(1f),textStyle=androidx.compose.ui.text.TextStyle(color=InkText,fontSize=13.sp),decorationBox={inner->Box{if(query.isEmpty())Text("جستجو در گفتگوها",color=Muted);inner()}})
                if(query.isNotEmpty())IconButton(onClick={query=""},modifier=Modifier.size(24.dp)){Icon(Icons.Default.Close,null,tint=Muted)}
            }
        }
        Row(Modifier.fillMaxWidth().horizontalScroll(rememberScrollState()).padding(top=10.dp),horizontalArrangement=Arrangement.spacedBy(7.dp)){
            FilterChip(selected=selectedFolder.isBlank(),onClick={selectedFolder=""},label={Text("همه")})
            FilterChip(selected=pinnedOnly,onClick={pinnedOnly=!pinnedOnly},label={Text("سنجاق‌شده")})
            folders.forEach{folder->FilterChip(selected=selectedFolder==folder,onClick={selectedFolder=if(selectedFolder==folder)"" else folder},label={Text(folder)})}
        }
        Text("${filtered.size} گفتگو",color=Muted,fontSize=11.sp,modifier=Modifier.padding(vertical=12.dp))
        if(filtered.isEmpty()){
            Column(Modifier.fillMaxWidth().weight(1f),horizontalAlignment=Alignment.CenterHorizontally,verticalArrangement=Arrangement.Center){
                Icon(Icons.Default.Forum,null,tint=Muted,modifier=Modifier.size(38.dp))
                Text(if(query.isBlank())"هنوز گفتگویی ثبت نشده است." else "نتیجه‌ای پیدا نشد.",color=Muted,fontSize=13.sp,modifier=Modifier.padding(top=12.dp))
            }
        }else{
            LazyColumn(Modifier.weight(1f),verticalArrangement=Arrangement.spacedBy(8.dp),contentPadding=PaddingValues(bottom=12.dp)){
                items(filtered){c->
                    Surface(Modifier.fillMaxWidth().clickable{onSelect(c.optLong("id"))},color=Panel,shape=RoundedCornerShape(15.dp),border=BorderStroke(1.dp,Hairline)){
                        Row(Modifier.padding(14.dp),verticalAlignment=Alignment.CenterVertically){
                            Box(Modifier.size(38.dp).clip(RoundedCornerShape(12.dp)).background(Panel2),contentAlignment=Alignment.Center){Icon(Icons.Default.ChatBubbleOutline,null,tint=Mint)}
                            Spacer(Modifier.width(12.dp))
                            Column(Modifier.weight(1f)){
                                Text(c.optString("title").ifBlank{"گفتگوی بدون عنوان"},color=InkText,fontWeight=FontWeight.SemiBold,fontSize=13.sp,maxLines=1)
                                Text(c.optString("preview"),color=Muted,fontSize=11.sp,maxLines=2,modifier=Modifier.padding(top=4.dp))
                            }
                            IconButton(onClick={folderTarget=c.optLong("id");folderName=c.optString("folder")}){Icon(Icons.Default.Folder,null,tint=if(c.optString("folder").isNotBlank())Mint else Muted)}
                            IconButton(onClick={onPin(c.optLong("id"),!c.optBoolean("pinned"))}){Icon(Icons.Default.PushPin,null,tint=if(c.optBoolean("pinned"))Mint else Muted)}
                            IconButton(onClick={deleteTarget=c.optLong("id")}){Icon(Icons.Default.DeleteOutline,null,tint=Muted)}
                            Icon(Icons.Default.ChevronRight,null,tint=Muted)
                        }
                    }
                }
            }
        }
    }
    if(deleteTarget!=0L){
        AlertDialog(onDismissRequest={deleteTarget=0L},containerColor=Panel,title={Text("حذف گفتگو",color=InkText)},text={Text("این گفتگو و پیام‌های آن حذف شوند؟",color=Muted)},confirmButton={TextButton(onClick={onDelete(deleteTarget);deleteTarget=0L}){Text("حذف",color=Color(0xFFFF9C8D))}},dismissButton={TextButton(onClick={deleteTarget=0L}){Text("انصراف",color=Muted)}})
    }
    if(folderTarget!=0L){
        AlertDialog(onDismissRequest={folderTarget=0L},containerColor=Panel,title={Text("پوشه گفتگو",color=InkText)},
            text={OutlinedTextField(value=folderName,onValueChange={folderName=it},label={Text("نام پوشه")},singleLine=true)},
            confirmButton={TextButton(onClick={onFolder(folderTarget,folderName);folderTarget=0L}){Text("ذخیره",color=Mint)}},
            dismissButton={TextButton(onClick={folderTarget=0L}){Text("انصراف",color=Muted)}})
    }
}
@Composable private fun ImageStudioScreen(models:List<ModelOption>,selected:String,onModel:(String)->Unit,prompt:String,onPrompt:(String)->Unit,result:String,busy:Boolean,onGenerate:()->Unit){
    var menu by remember{mutableStateOf(false)}
    val imageBitmap=remember(result){
        try{
            if(result.startsWith("data:image")&&result.contains(",")){
                val bytes=Base64.decode(result.substringAfter(","),Base64.DEFAULT)
                BitmapFactory.decodeByteArray(bytes,0,bytes.size)?.asImageBitmap()
            }else null
        }catch(_:Exception){null}
    }
    Column(Modifier.fillMaxSize().verticalScroll(rememberScrollState()).padding(16.dp)){
        Text("استودیو تصویر",color=InkText,fontSize=23.sp,fontWeight=FontWeight.Bold)
        Text("هزینه تولید بر اساس مصرف واقعی محاسبه می‌شود.",color=Muted,fontSize=12.sp,modifier=Modifier.padding(vertical=10.dp))
        Box{TextButton(onClick={menu=true}){Text(models.firstOrNull{it.id==selected}?.name?:"انتخاب مدل تصویر",color=Mint)}
            DropdownMenu(menu,{menu=false}){models.forEach{m->DropdownMenuItem(text={Text(m.name,color=InkText)},onClick={onModel(m.id);menu=false},enabled=m.allowed)}}
        }
        LabelText("توضیح تصویر")
        Surface(Modifier.fillMaxWidth(),color=Panel,shape=RoundedCornerShape(14.dp),border=BorderStroke(1.dp,Hairline)){
            BasicTextField(prompt,onPrompt,Modifier.fillMaxWidth().heightIn(min=110.dp).padding(14.dp),textStyle=androidx.compose.ui.text.TextStyle(color=InkText,fontSize=14.sp,lineHeight=22.sp),
                decorationBox={inner->Box{if(prompt.isEmpty())Text("تصویری که می‌خواهی بساز را با جزئیات توصیف کن...",color=Muted);inner()}})
        }
        Spacer(Modifier.height(12.dp));PrimaryButton("ساخت تصویر",busy,onGenerate,selected.isNotBlank())
        if(result.isNotBlank()){
            Spacer(Modifier.height(14.dp))
            when{
                imageBitmap!=null->Image(bitmap=imageBitmap,contentDescription="تصویر تولیدشده",modifier=Modifier.fillMaxWidth().heightIn(max=480.dp),contentScale=androidx.compose.ui.layout.ContentScale.Fit)
                result.startsWith("https://")||result.startsWith("http://")->AsyncImage(model=result,contentDescription="تصویر تولیدشده",modifier=Modifier.fillMaxWidth().heightIn(max=480.dp))
                else->Text("خروجی تصویر دریافت شد اما قالب آن قابل نمایش نیست.",color=Muted,fontSize=11.sp)
            }
        }
    }
}
