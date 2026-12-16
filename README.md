# BIST Teknik Gözlem Köprüsü

Bu repo, BIST hisselerinde SMA 5/8/13 tabanlı teknik koşulları günlük kapanış verileriyle tarar. Yeni gözlemleri T+1, T+3 ve T+5 işlem günlerinde tekrar değerlendirir. Sonuçları Telegram'a gönderir ve Android uygulamasının okuyacağı `automation/output/feed.json` dosyasını üretir.

Sistem yalnızca teknik gözlem ve arşivleme içindir. Gerçek veya sanal işlem, portföy emri, hedef ya da stop üretmez.

## Hisse evreni ve veri kalitesi

12 Aralık 2026 güncellemesi: [BIST'in 1 Ekim 2026 pazar dağılımı](https://kap.org.tr/tr/api/file/download/4028328da0b8438601a0c5499df02818) ile mevcut liste birleştirildi. Doğrulanan 19 eski kod ve kot dışı ARTI/ROYAL çıkarıldı; diğer pazarlardaki mevcut kodlar korundu. Geçici olarak işlem sırası kapatılan YGYO listede tutulur; veri geldiğinde yeniden taranabilir.

- Sembol listesi: `automation/tickers.txt` (tekil semboller).
- `requestedSymbols`: istenen toplam; `scannedSymbols`: en az 25 geçerli barı olan; `failedSymbols`: alınamayan/yetersiz veri sayısı (önceki sayısal alan korunur).
- `dataUnavailable`: veri alınamayan semboller, neden kodu ve mümkünse mevcut/gerekli bar sayısı. **NO_DATA** (geçerli fiyat verisi yok), **INSUFFICIENT_HISTORY** (25 bardan az), **DOWNLOAD_ERROR** (indirme istisnası). Veri yokluğu tek başına kot dışı kalındığı anlamına gelmez.
- `staleData`: eldeki en güncel piyasa tarihine ulaşmayan, fakat geçmiş verisi bulunan semboller; son veri tarihi belirtilir.
- `status`: eksik veri varsa **Kısmi veri**, aksi halde **Güncel**; tüm tarama başarısızsa **Hata**. Telegram'da ayrı eksik veri özeti, feed'de eksiksiz liste bulunur.
- `nadarayaDataUnavailable`, `nadarayaInsufficientHistory` ve `nadarayaStaleData`: Nadaraya modülünün veri eksikleri (minimum 998 bar gereken uzun geçmiş eksikliği ayrıca gösterilir).

SMA, hacim, Nadaraya ve takip hesapları değiştirilmemiştir. Eski gözlem/takip kayıtları arşiv olarak korunur. İleride yeni halka arz veya kod değişikliği olduğunda listeyi KAP/BIST ile doğrulayarak güncelleyin; yalnızca bir veri hatasına dayanarak sembol silmeyin.

## Nadaraya radar

Mevcut SMA/Momentum/Pullback/Zayıflama tarama mantığı değiştirilmeden, bağımsız `automation/nadaraya.py` modülü eklenmiştir. Ana tarama tamamlandıktan sonra bu modül `feed.json` içine ayrı bir `nadaraya` bölümü ekler.

Nadaraya hesabı repaint kullanmayan endpoint yöntemiyle yapılır. Varsayılan parametreler:

- Bandwidth: `8`
- Multiplier: `3`
- Gaussian lookback: `500` bar
- MAE: `499` bar
- RSI: `14`
- ADX: `14`

Üretilen durumlar:

- `İzle`: fiyat kanalın alt %10 bölgesinde.
- `AL Adayı`: gün içinde alt bandın altına sarkma var, dönüş teyidi henüz yok.
- `AL`: alt bant altına sarkıp kanal içine dönüş + RSI yukarı dönüş + ADX filtresi.
- `SAT Yaklaşıyor`: kanal konumu %90 ve üzeri + RSI teyidi.
- `SAT`: kanal konumu %95 ve üzeri + RSI teyidi.
- `Güçlü SAT`: üst bandı aşıp yeniden kanal içine dönüş + RSI aşağı dönüş.

`nadaraya` bölümü; fiyat, alt/üst bant, NWE tahmini, kanal konumu, RSI, ADX, sinyal ve açıklama alanlarını içerir. Bu bölüm Android uygulamada ayrı bir **Nadaraya** sekmesi/filtre grubu olarak gösterilmek üzere tasarlanmıştır.

## Takip durumları

- `Teyit aldı`: İlgili stratejinin teknik yapısı sonraki işlem gününde korunmuştur.
- `Kısmi teyit`: Fiyat yapısı korunurken hacim veya ortalama koşullarından biri zayıflamıştır.
- `Teyit gelmedi`: İlk teknik yapı tam olarak korunmamıştır.
- `Tersine döndü`: Fiyat, ilk gözlemin ters yönündeki ortalama bölgesine geçmiştir.
- `Veri bekleniyor`: İlgili T+ günü henüz oluşmamıştır.

Bu etiketler AL/SAT tavsiyesi değil, kurala dayalı teknik durum açıklamasıdır.

## Bir defalık ayarlar

1. Repo, Android uygulamasının anonim feed dosyasını anahtarsız okuyabilmesi için public olmalıdır.
2. `Settings > Secrets and variables > Actions` bölümünde `TELEGRAM_TOKEN` ve `TELEGRAM_CHAT_ID` secret değerleri tanımlanır.
3. `Actions > BIST teknik gözlem > Run workflow` ile ilk tarama başlatılır.
4. Android uygulamasına şu adres kaydedilir:

   `https://raw.githubusercontent.com/Semih-borsa/bist-teknik-radar/main/automation/output/feed.json`

Diğer tarama repoları bu projeden bağımsızdır ve değiştirilmez.

## Telegram sorun giderme

- `TELEGRAM_TOKEN`, BotFather'ın verdiği iki nokta içeren değerin tamamıdır.
- `TELEGRAM_CHAT_ID`, `getUpdates` yanıtındaki `chat.id` değeridir; yalnız rakamlardan oluşur (gruplarda başında `-` olabilir).
- Botla özel sohbette önce **Start** seçilmeli ve en az bir mesaj gönderilmelidir.
- Telegram geçici olarak mesajı reddetse bile tarama ve feed güncellemesi artık tamamlanır; hata açıklaması Actions kaydında görünür.

## Tamamlanmış seans koruması

Her iki tarayıcı gerçek çalıştırma saatini Europe/Istanbul ile kontrol eder. [BIST Pay Piyasası işlem saatlerindeki](https://www.borsaistanbul.com/piyasalar/pay-piyasasi/islem-saatleri) 18:10 kapanışından sonra 15 dakika tampon uygulanır. Hafta sonu ve [resmî tam gün tatillerinde](https://www.borsaistanbul.com/resmi-tatil-gunleri) tarama yapılmaz; yarım günler için de daha erken taramaya izin verilmez. Tanımlanmamış takvim yılı tahmin edilmez: resmî takvim yayımlandığında `automation/completed_session.py` güncellenmelidir. Seans tamamlanmadıysa ya da beklenen tarihe ait geçerli veri hiç yoksa çalışma nedeni konsolda açıklanır, feed ve takip korunur, Telegram gönderilmez. Olası olağanüstü seans değişiklikleri için BIST duyurularına bakın.

Her sembolde yalnızca beklenen tarihli son bar kabul edilir. Eski veri ayrı görünür; birebir tekrar tekilleştirilir, çelişen tekrar reddedilir. T+ günleri borsa takviminden gelir; sembol verisi eksikse daha sonraki günün sonucu onun yerine yazılmaz. Doğrulama, seans ve bar tarihini kapsar; kaynak kapanış yayınının borsa tarafından sertifikalandığı anlamına gelmez.

15 ve 16 Aralık 2026'nın seans içi gözlem ve takip sonuçları aktif listeden ayrılarak `provisionalQuarantine` alanında tutulur. Özgün feed'ler [15 Aralık](https://github.com/Semih-borsa/bist-teknik-radar/blob/b573316f790770447172e88fc4bc8bb88034a9a3/automation/output/feed.json) ve [16 Aralık](https://github.com/Semih-borsa/bist-teknik-radar/blob/3f8e578e22d515b3244adbb7ab675340063f7970/automation/output/feed.json) commitlerinde değişmeden durur. Daha eski geçmiş bu işlemle doğrulanmaz. Bu geçiş herhangi bir backfill veya Telegram gönderimi yapmaz.
