package ai.drn.app

import android.content.Context
import android.os.Bundle
import androidx.activity.ComponentActivity
import androidx.activity.compose.setContent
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
import androidx.compose.ui.text.input.KeyboardType
import androidx.compose.ui.unit.*
import androidx.security.crypto.EncryptedSharedPreferences
import androidx.security.crypto.MasterKey
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.launch
import kotlinx.coroutines.withContext
import okhttp3.MediaType.Companion.toMediaType
import okhttp3.OkHttpClient
import okhttp3.Request
import okhttp3.RequestBody.Companion.toRequestBody
import org.json.JSONArray
import org.json.JSONObject
import java.util.concurrent.TimeUnit

private val Bg=Color(0xFF0E141C)
private val Panel=Color(0xFF182330)
private val Panel2=Color(0xFF202E3C)
private val Mint=Color(0xFF83E0BA)
private val TextC=Color(0xFFEAF1F5)
private val Muted=Color(0xFF91A2B1)
private val BorderC=Color.White.copy(alpha=.09f)

class MainActivity:ComponentActivity(){
 override fun onCreate(savedInstanceState:Bundle?){super.onCreate(savedInstanceState)
  window.statusBarColor=android.graphics.Color.rgb(14,20,28);window.navigationBarColor=android.graphics.Color.rgb(14,20,28)
  setContent{DrnApp(this)}
 }
}
private class Store(ctx:Context){
 private val prefs by lazy{
  val key=MasterKey.Builder(ctx).setKeyScheme(MasterKey.KeyScheme.AES256_GCM).build()
  EncryptedSharedPreferences.create(ctx,"drn_secure",key,EncryptedSharedPreferences.PrefKeyEncryptionScheme.AES256_SIV,EncryptedSharedPreferences.PrefValueEncryptionScheme.AES256_GCM)
 }
 fun get(k:String)=prefs.getString(k,"")?:""
 fun put(k:String,v:String){prefs.edit().putString(k,v).apply()}
 fun del(k:String){prefs.edit().remove(k).apply()}
}
private class Api(private val store:Store){
 private val http=OkHttpClient.Builder().connectTimeout(20,TimeUnit.SECONDS).readTimeout(180,TimeUnit.SECONDS).build()
 private val media="application/json; charset=utf-8".toMediaType()
 fun base()=store.get("api_base").trim().trimEnd('/')
 fun base(v:String)=store.put("api_base",v.trim().trimEnd('/'))
 fun token()=store.get("token")
 fun token(v:String)=store.put("token",v)
 fun logout()=store.del("token")
 fun call(path:String,method:String="GET",body:JSONObject?=null,auth:Boolean=true):JSONObject{
  val root=base();if(!root.startsWith("https://")&&!root.startsWith("http://"))throw IllegalStateException("آدرس API را وارد کنید.")
  val b=Request.Builder().url(root+path).header("Accept","application/json")
  if(auth&&token().isNotBlank())b.header("Authorization","Bearer ${token()}")
  if(method=="GET")b.get() else b.method(method,(body?:JSONObject()).toString().toRequestBody(media))
  http.newCall(b.build()).execute().use{r->
   val raw=r.body?.string().orEmpty();val obj=try{JSONObject(raw)}catch(_:Exception){JSONObject()}
   if(!r.isSuccessful)throw IllegalStateException(obj.optString("detail").ifBlank{"خطای سرور ${r.code}"})
   return obj
  }
 }
}
private data class Line(val user:Boolean,val text:String)
private data class Model(val id:String,val name:String,val tier:String,val allowed:Boolean,val required:String)
private data class Plan(val id:String,val price:Int,val text:Int,val images:Int,val grant:Double)

@Composable private fun DrnApp(ctx:Context){
 val store=remember{Store(ctx)};val api=remember{Api(store)};val scope=rememberCoroutineScope()
 var base by remember{mutableStateOf(store.get("api_base"))}
 var logged by remember{mutableStateOf(api.token().isNotBlank())}
 var linked by remember{mutableStateOf(false)}
 var page by remember{mutableStateOf("chat")}
 var phone by remember{mutableStateOf("")};var otp by remember{mutableStateOf("")};var pair by remember{mutableStateOf("")};var sent by remember{mutableStateOf(false)}
 var busy by remember{mutableStateOf(false)};var error by remember{mutableStateOf("")};var info by remember{mutableStateOf("")}
 var plan by remember{mutableStateOf("free")};var balance by remember{mutableStateOf(0.0)};var expiry by remember{mutableStateOf("")}
 var models by remember{mutableStateOf(listOf<Model>())};var imageModels by remember{mutableStateOf(listOf<Model>())};var model by remember{mutableStateOf("")};var imageModel by remember{mutableStateOf("")}
 var modelMenu by remember{mutableStateOf(false)}
 var chats by remember{mutableStateOf(listOf<JSONObject>())};var cid by remember{mutableStateOf(0L)}
 var lines by remember{mutableStateOf(listOf<Line>())};var prompt by remember{mutableStateOf("")}
 var web by remember{mutableStateOf(false)};var research by remember{mutableStateOf(false)};var thinking by remember{mutableStateOf(false)}
 var imagePrompt by remember{mutableStateOf("")};var imageResult by remember{mutableStateOf("")}
 var plans by remember{mutableStateOf(listOf<Plan>())};var invoice by remember{mutableStateOf("")};var invoiceId by remember{mutableStateOf(0)};var paymentUrl by remember{mutableStateOf("")}
 fun task(block:suspend()->Unit){if(busy)return;busy=true;error="";info="";scope.launch{try{block()}catch(e:Exception){error=e.message?:"خطای نامشخص"}finally{busy=false}}}
 suspend fun me(){val o=withContext(Dispatchers.IO){api.call("/me")};plan=o.optString("plan","free");balance=o.optJSONObject("wallet")?.optDouble("balance",0.0)?:0.0;expiry=o.optString("expires_at");linked=o.optBoolean("telegram_linked",false)}
 suspend fun getModels(){val o=withContext(Dispatchers.IO){api.call("/models")};val a=o.optJSONArray("models")?:JSONArray();models=(0 until a.length()).mapNotNull{a.optJSONObject(it)?.let{m->Model(m.optString("id"),m.optString("name"),m.optString("tier"),m.optBoolean("available"),m.optString("required_plan"))}};if(models.none{it.id==model&&it.allowed})model=models.firstOrNull{it.allowed}?.id.orEmpty();val im=o.optJSONArray("image_models")?:JSONArray();imageModels=(0 until im.length()).mapNotNull{im.optJSONObject(it)?.let{m->Model(m.optString("id"),m.optString("name"),"image",m.optBoolean("available"),m.optString("required_plan"))}};if(imageModels.none{it.id==imageModel&&it.allowed})imageModel=imageModels.firstOrNull{it.allowed}?.id.orEmpty()}
 suspend fun getChats(){val o=withContext(Dispatchers.IO){api.call("/chats")};val a=o.optJSONArray("items")?:JSONArray();chats=(0 until a.length()).mapNotNull{a.optJSONObject(it)}}
 suspend fun loadChat(id:Long){cid=id;val o=withContext(Dispatchers.IO){api.call("/chats/$id/messages")};val a=o.optJSONArray("items")?:JSONArray();lines=(0 until a.length()).mapNotNull{a.optJSONObject(it)?.let{m->Line(m.optString("role")=="user",m.optString("content"))}}}
 LaunchedEffect(logged){if(logged){try{me();if(linked){getModels();getChats()}}catch(e:Exception){error=e.message?:"اتصال برقرار نشد"}}}
 MaterialTheme(colorScheme=darkColorScheme(primary=Mint,background=Bg,surface=Panel,onSurface=TextC)){
  Column(Modifier.fillMaxSize().background(Bg)){
   Row(Modifier.fillMaxWidth().padding(horizontal=14.dp,vertical=9.dp),verticalAlignment=Alignment.CenterVertically){
    Box(Modifier.size(34.dp).clip(RoundedCornerShape(11.dp)).background(Brush.linearGradient(listOf(Mint,Color(0xFF4F9CB0)))),contentAlignment=Alignment.Center){Text("D",color=Bg,fontSize=22.sp,fontWeight=FontWeight.Black)}
    Spacer(Modifier.width(10.dp));Column(Modifier.weight(1f)){Text("DRN AI",color=TextC,fontWeight=FontWeight.ExtraBold,letterSpacing=2.sp);Text("INTELLIGENCE, REFINED",color=Muted,fontSize=8.sp,letterSpacing=1.2.sp)}
    if(logged&&linked){IconButton(onClick={page="account"}){Icon(Icons.Default.AccountCircle,null,tint=TextC)};IconButton(onClick={task{val o=withContext(Dispatchers.IO){api.call("/chats","POST")};cid=o.optLong("id");lines=emptyList();page="chat"}}){Icon(Icons.Default.Add,null,tint=Mint)}}
   }
   when{
    !logged->Column(Modifier.fillMaxSize().verticalScroll(rememberScrollState()).padding(22.dp),verticalArrangement=Arrangement.Center){
     Brand();Spacer(Modifier.height(20.dp));Text("ورود به Drn AI",color=TextC,fontSize=25.sp,fontWeight=FontWeight.Bold);Text("یک حساب مشترک برای اپ و ربات تلگرام",color=Muted,fontSize=13.sp,modifier=Modifier.padding(vertical=12.dp))
     Label("آدرس API سرور");Field(base,{base=it;api.base(it)},"https://your-api-domain.com",KeyboardType.Uri)
     Spacer(Modifier.height(12.dp));Label("شماره تلفن همراه با کد کشور");Field(phone,{phone=it},"+98912...",KeyboardType.Phone)
     if(sent){Spacer(Modifier.height(12.dp));Label("کد تأیید");Field(otp,{otp=it},"000000",KeyboardType.Number)}
     Spacer(Modifier.height(16.dp));Action(if(busy)"در حال اتصال..." else if(sent)"تأیید و ورود" else "دریافت کد",busy){task{api.base(base);if(!sent){withContext(Dispatchers.IO){api.call("/auth/request-otp","POST",JSONObject().put("phone",phone),false)};sent=true;info="کد ورود ارسال شد."}else{val o=withContext(Dispatchers.IO){api.call("/auth/verify-otp","POST",JSONObject().put("phone",phone).put("code",otp),false)};api.token(o.optString("access_token"));logged=true;me();if(linked){getModels();getChats()}}}}
    }
    logged&&!linked->Column(Modifier.fillMaxSize().padding(24.dp),verticalArrangement=Arrangement.Center){
     Brand();Spacer(Modifier.height(22.dp));Text("اتصال حساب تلگرام",color=TextC,fontSize=24.sp,fontWeight=FontWeight.Bold);Text("در ربات Drn AI دستور /app_pair را اجرا کن و کد ۸ رقمی را اینجا وارد کن. کد ۵ دقیقه اعتبار دارد.",color=Muted,fontSize=14.sp,lineHeight=22.sp,modifier=Modifier.padding(vertical=16.dp));Field(pair,{pair=it.filter(Char::isDigit).take(8)},"12345678",KeyboardType.Number);Spacer(Modifier.height(16.dp));Action("اتصال حساب",busy){task{withContext(Dispatchers.IO){api.call("/auth/link-telegram","POST",JSONObject().put("code",pair))};me();getModels();getChats();info="حساب متصل شد."}}
    }
    else->when(page){
     "account"->Column(Modifier.fillMaxSize().verticalScroll(rememberScrollState()).padding(18.dp)){Text("حساب کاربری",color=TextC,fontSize=23.sp,fontWeight=FontWeight.Bold);Spacer(Modifier.height(12.dp));Info("پلن فعال",plan.uppercase(),"اعتبار تا: ${expiry.take(10).ifBlank{"—"}}");Spacer(Modifier.height(9.dp));Info("کیف پول Drn","${"%.1f".format(balance)} توکن","هزینه مدل‌های پولی جداگانه کسر می‌شود.");Spacer(Modifier.height(18.dp));Action("اشتراک‌ها",false){page="plans"};Spacer(Modifier.height(8.dp));Action("خروج از حساب",false){task{withContext(Dispatchers.IO){api.call("/auth/logout","POST")};api.logout();logged=false;linked=false}}
     }
     "plans"->{
      LaunchedEffect(Unit){task{val o=withContext(Dispatchers.IO){api.call("/subscriptions")};val a=o.optJSONArray("plans")?:JSONArray();plans=(0 until a.length()).mapNotNull{a.optJSONObject(it)?.let{p->Plan(p.optString("id"),p.optInt("price_toman"),p.optInt("daily_text"),p.optInt("daily_image_generation"),p.optDouble("wallet_grant"))}}}}
      Column(Modifier.fillMaxSize().verticalScroll(rememberScrollState()).padding(15.dp)){Text("اشتراک‌های Drn AI",color=TextC,fontSize=23.sp,fontWeight=FontWeight.Bold);plans.forEach{p->Surface(Modifier.fillMaxWidth().padding(top=9.dp),color=Panel,shape=RoundedCornerShape(16.dp),border=BorderStroke(1.dp,BorderC)){Column(Modifier.padding(14.dp)){Row(verticalAlignment=Alignment.CenterVertically){Text(p.id.uppercase(),color=Mint,fontWeight=FontWeight.Bold);Spacer(Modifier.weight(1f));Text(if(p.price==0)"رایگان" else "${p.price} تومان",color=TextC)};Text("${p.text} پیام روزانه · ${p.images} تصویر · ${p.grant} توکن Drn",color=Muted,fontSize=11.sp,modifier=Modifier.padding(vertical=8.dp));if(p.id!="free")TextButton(onClick={task{val o=withContext(Dispatchers.IO){api.call("/subscriptions/purchase","POST",JSONObject().put("plan",p.id))};invoiceId=o.optInt("invoice_id");paymentUrl=o.optString("payment_url");invoice="فاکتور #$invoiceId · ${o.optInt("amount_toman")} تومان\nاعتبار: ${o.optDouble("wallet_grant")} توکن\n${o.optString("bank_details")}";info="فاکتور ساخته شد."}}){Text("خرید اشتراک",color=Mint)}}}}
      if(invoice.isNotBlank()){Text(invoice,color=TextC,modifier=Modifier.padding(12.dp));if(paymentUrl.isNotBlank())Text(paymentUrl,color=Mint);Action("ثبت پرداخت برای بررسی",busy){task{withContext(Dispatchers.IO){api.call("/payments/$invoiceId/submit","POST")};info="برای بررسی مدیر ثبت شد."}}}
     }
     "history"->Column(Modifier.fillMaxSize().padding(15.dp)){Text("تاریخچه",color=TextC,fontSize=22.sp,fontWeight=FontWeight.Bold);LazyColumn{items(chats){c->Surface(Modifier.fillMaxWidth().padding(top=8.dp).clickable{task{loadChat(c.optLong("id"));page="chat"}},color=Panel,shape=RoundedCornerShape(14.dp)){Column(Modifier.padding(13.dp)){Text(c.optString("title"),color=TextC);Text(c.optString("preview"),color=Muted,fontSize=11.sp,maxLines=2)}}}}}
     "image"->Column(Modifier.fillMaxSize().verticalScroll(rememberScrollState()).padding(16.dp)){Text("استودیو تصویر",color=TextC,fontSize=22.sp,fontWeight=FontWeight.Bold);var expanded by remember{mutableStateOf(false)};Box{TextButton(onClick={expanded=true}){Text(imageModels.firstOrNull{it.id==imageModel}?.name?:"انتخاب مدل تصویر",color=Mint)};DropdownMenu(expanded,{expanded=false}){imageModels.forEach{m->DropdownMenuItem(text={Text(m.name,color=TextC)},onClick={imageModel=m.id;expanded=false},enabled=m.allowed)}}};Field(imagePrompt,{imagePrompt=it},"توضیح تصویر را بنویس...",KeyboardType.Text);Spacer(Modifier.height(12.dp));Action("ساخت تصویر",busy||imageModel.isBlank()){task{val o=withContext(Dispatchers.IO){api.call("/images/generate","POST",JSONObject().put("prompt",imagePrompt).put("model",imageModel))};imageResult=o.optString("image");info="تصویر ساخته شد؛ ${o.optDouble("wallet_charged")} توکن کسر شد.";me()}};if(imageResult.isNotBlank())Text(imageResult,color=Mint,fontSize=11.sp,modifier=Modifier.padding(top=14.dp))}
     else->Column(Modifier.fillMaxSize().padding(horizontal=14.dp)){
      Row(Modifier.fillMaxWidth().padding(vertical=8.dp),verticalAlignment=Alignment.CenterVertically){Column(Modifier.weight(1f)){Text("فضای هوشمند",color=Muted,fontSize=11.sp);Text("گفت‌وگوی جدید",color=TextC,fontSize=19.sp,fontWeight=FontWeight.Bold)};Box{TextButton(onClick={modelMenu=true}){Text(models.firstOrNull{it.id==model}?.name?:"انتخاب مدل",color=Mint)};DropdownMenu(modelMenu,{modelMenu=false}){models.forEach{m->DropdownMenuItem(text={Column{Text(m.name,color=TextC);if(!m.allowed)Text("نیازمند ${m.required.uppercase()}",color=Muted,fontSize=10.sp)}},onClick={model=m.id;modelMenu=false},enabled=m.allowed)}}}}
      if(lines.isEmpty()){Spacer(Modifier.weight(.35f));Brand();Spacer(Modifier.height(18.dp));Text("از کجا شروع کنیم؟",color=TextC,fontSize=24.sp,fontWeight=FontWeight.Bold,modifier=Modifier.align(Alignment.CenterHorizontally));Text("ایده‌ات را بنویس؛ Drn AI همراهت است.",color=Muted,fontSize=12.sp,modifier=Modifier.align(Alignment.CenterHorizontally).padding(top=7.dp));Spacer(Modifier.weight(.5f))}else LazyColumn(Modifier.weight(1f),verticalArrangement=Arrangement.spacedBy(14.dp),contentPadding=PaddingValues(vertical=12.dp)){items(lines){l->Row(Modifier.fillMaxWidth(),horizontalArrangement=if(l.user)Arrangement.End else Arrangement.Start){Surface(color=if(l.user)Panel2 else Color.Transparent,shape=RoundedCornerShape(16.dp),border=if(l.user)BorderStroke(1.dp,BorderC)else null,modifier=Modifier.widthIn(max=320.dp)){Text(l.text,color=TextC,fontSize=14.sp,lineHeight=22.sp,modifier=Modifier.padding(13.dp))}}}}
      if(plan in listOf("plus","pro","max"))Row(horizontalArrangement=Arrangement.spacedBy(6.dp)){FilterChip(web,{web=!web},label={Text("وب‌سرچ")});if(plan in listOf("pro","max")){FilterChip(research,{research=!research},label={Text("Deep Research")});FilterChip(thinking,{thinking=!thinking},label={Text("تفکر")})}}
      Surface(Modifier.fillMaxWidth().padding(vertical=12.dp),color=Panel,shape=RoundedCornerShape(22.dp),border=BorderStroke(1.dp,BorderC)){Column(Modifier.padding(10.dp)){BasicTextField(prompt,{prompt=it},Modifier.fillMaxWidth().defaultMinSize(minHeight=54.dp).padding(6.dp),textStyle=androidx.compose.ui.text.TextStyle(color=TextC,fontSize=14.sp),decorationBox={inner->Box{if(prompt.isEmpty())Text("پیامت را برای Drn AI بنویس...",color=Muted);inner()}});Row(verticalAlignment=Alignment.CenterVertically){TextButton(onClick={page="image"}){Icon(Icons.Default.Image,null,tint=Mint);Text("تصویر",color=Muted)};TextButton(onClick={page="history"}){Icon(Icons.Default.History,null,tint=Muted);Text("تاریخچه",color=Muted)};Spacer(Modifier.weight(1f));IconButton(onClick={task{val o=withContext(Dispatchers.IO){api.call("/chats","POST")};cid=o.optLong("id");lines=emptyList()}}){Icon(Icons.Default.Add,null,tint=Muted)};IconButton(onClick={task{val text=prompt.trim();if(text.isNotEmpty()){if(cid==0L){val o=withContext(Dispatchers.IO){api.call("/chats","POST")};cid=o.optLong("id")};lines=lines+Line(true,text);prompt="";val o=withContext(Dispatchers.IO){api.call("/chat","POST",JSONObject().put("text",text).put("model",model).put("conversation_id",cid).put("web_search",web).put("deep_research",research).put("thinking",thinking))};lines=lines+Line(false,o.optString("answer"));me();getChats()}}}){if(busy)CircularProgressIndicator(Modifier.size(20.dp),color=Mint,strokeWidth=2.dp)else Icon(Icons.Default.ArrowUpward,null,tint=Mint)}}}}
     }
    }
   }
   if(error.isNotBlank()||info.isNotBlank())Surface(Modifier.fillMaxWidth().padding(10.dp),color=Panel2,shape=RoundedCornerShape(13.dp)){Row(Modifier.padding(10.dp),verticalAlignment=Alignment.CenterVertically){Icon(if(error.isNotBlank())Icons.Default.ErrorOutline else Icons.Default.CheckCircle,null,tint=if(error.isNotBlank())Color(0xFFFF9C8D)else Mint);Spacer(Modifier.width(8.dp));Text(error.ifBlank{info},color=TextC,fontSize=11.sp,modifier=Modifier.weight(1f));IconButton(onClick={error="";info=""}){Icon(Icons.Default.Close,null,tint=Muted)}}}
  }
 }
}
@Composable private fun Brand(){Box(Modifier.size(64.dp).clip(RoundedCornerShape(21.dp)).background(Brush.linearGradient(listOf(Mint,Color(0xFF4F9CB0)))),contentAlignment=Alignment.Center){Text("D",fontSize=38.sp,color=Bg,fontWeight=FontWeight.Black)}}
@Composable private fun Label(s:String){Text(s,color=Muted,fontSize=12.sp,modifier=Modifier.padding(bottom=6.dp))}
@Composable private fun Field(v:String,change:(String)->Unit,hint:String,k:KeyboardType){Surface(Modifier.fillMaxWidth(),color=Panel,shape=RoundedCornerShape(13.dp),border=BorderStroke(1.dp,BorderC)){BasicTextField(v,change,Modifier.fillMaxWidth().padding(14.dp),textStyle=androidx.compose.ui.text.TextStyle(color=TextC,fontSize=14.sp),keyboardOptions=KeyboardOptions(keyboardType=k),decorationBox={inner->Box{if(v.isEmpty())Text(hint,color=Muted);inner()}})}}
@Composable private fun Action(label:String,busy:Boolean,onClick:()->Unit){Button(onClick=onClick,enabled=!busy,modifier=Modifier.fillMaxWidth().height(48.dp),colors=ButtonDefaults.buttonColors(containerColor=Mint,contentColor=Bg),shape=RoundedCornerShape(14.dp)){if(busy)CircularProgressIndicator(Modifier.size(18.dp),color=Bg,strokeWidth=2.dp)else Text(label,fontWeight=FontWeight.Bold)}}
@Composable private fun Info(title:String,value:String,note:String){Surface(Modifier.fillMaxWidth(),color=Panel,shape=RoundedCornerShape(16.dp),border=BorderStroke(1.dp,BorderC)){Column(Modifier.padding(14.dp)){Text(title,color=Muted,fontSize=11.sp);Text(value,color=TextC,fontSize=19.sp,fontWeight=FontWeight.Bold,modifier=Modifier.padding(vertical=5.dp));Text(note,color=Muted,fontSize=11.sp)}}}
