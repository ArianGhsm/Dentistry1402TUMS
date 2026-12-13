<?php
declare(strict_types=1);
/** Delivery-aware reconciliation for the finalized department seminar registry. */
if (PHP_SAPI !== 'cli') { http_response_code(404); exit; }
if (realpath((string) ($_SERVER['SCRIPT_FILENAME'] ?? '')) === __FILE__) {
    register_shutdown_function(static function (): void {
        if ((int) http_response_code() >= 400) exit(1);
    });
}
if (!function_exists('dent_term7_seminar_gregorian_dates')) {
    require_once '/srv/dentistry1402/shared/server-only/seminar/reminders.php';
}
if (!function_exists('dent_bot_notification_delivery_key')) {
    require_once '/srv/dentistry1402/current/public_html/api/bot_store.php';
}

const SEM_RELIABLE_SOURCE = 'oral-seminar-r2-department';
const SEM_RELIABLE_PREFIX = 'oral-seminar-r2-department-20261118-v1:';
const SEM_RELIABLE_ALERT_SOURCE = 'oral-seminar-r2-owner-alert';

function sem_reliable_plan(array $row, DateTimeImmutable $now, bool $includeExpired = false): ?array {
    $dates = dent_term7_seminar_gregorian_dates();
    $day = $dates[$row['jalaliDate']] ?? null;
    if (!$day instanceof DateTimeImmutable) throw new RuntimeException('Invalid canonical presentation date');
    [$h,$m] = array_map('intval',explode(':',$row['classStart']));
    $deadline = $day->setTime($h,$m);
    if (!$includeExpired && $now >= $deadline) return null;
    $phases = $row['reminders'];
    $phases['today'] = ['label'=>'صبح روز ارائه','publishAt'=>$day->setTime(7,0)->format(DATE_ATOM)];
    $latest = null;
    foreach ($phases as $phase => $slot) {
        $at = new DateTimeImmutable($slot['publishAt']);
        // The official department plan did not exist before this timestamp.
        if ($at < new DateTimeImmutable('2026-11-18 00:00:00',new DateTimeZone('Asia/Tehran')) || $at > $now) continue;
        if ($latest !== null && $at <= $latest['at']) continue;
        $latest = ['phase'=>$phase,'at'=>$at,'label'=>$slot['label']];
    }
    if ($latest === null) return null;
    $phase = $latest['phase'];
    $onDay = $now->format('Y-m-d') === $latest['at']->format('Y-m-d');
    $label = $onDay ? $latest['label'] : 'ارائهٔ پیش رو';
    $lead = $phase === 'today' ? '🎤 امروز ارائهٔ سمینار بیماری‌های دهان عملی ۱ دارید.'
        : ($onDay ? '🎤 '.$latest['label'].' تا ارائهٔ سمینار بیماری‌های دهان عملی ۱ شما باقی مانده است.'
        : '🎤 یادآوری ارائهٔ پیش روی سمینار بیماری‌های دهان عملی ۱ شما.');
    $body = $lead."\n\n"
        .'📅 تاریخ: '.$row['weekdayLabel'].' '.dent_to_fa_digits($row['jalaliDate'])."\n"
        .'⏰ ساعت: '.dent_to_fa_digits($row['classStart'].' تا '.$row['classEnd'])."\n"
        .'👥 گروه: '.dent_to_fa_digits((string)$row['group'])."\n"
        .'📚 موضوع: '.$row['topic']
        .($row['partnerNames']===[]?'':"\n".'👥 هم‌ارائه: '.implode('، ',$row['partnerNames']))
        .(!empty($row['compensatory'])?"\n".'📌 جلسهٔ جبرانی طبق برنامهٔ بخش':'');
    $key = SEM_RELIABLE_PREFIX.$row['studentNumber'].':'.$row['jalaliDate'].':'.$phase;
    return ['key'=>$key,'studentNumber'=>$row['studentNumber'],'date'=>$row['jalaliDate'],'phase'=>$phase,'at'=>$latest['at'],'deadline'=>$deadline,
        'candidate'=>['source'=>SEM_RELIABLE_SOURCE,'sourceKey'=>$key,'title'=>'🎤 یادآوری ارائهٔ سمینار | '.$label,'body'=>$body,'tone'=>'accent',
        'ctaHref'=>'/seminar/','ctaLabel'=>'📅 مشاهدهٔ برنامهٔ شخصی','meta'=>['important'=>true]]];
}

function sem_reliable_index(array $deliveries): array {
    $index = [];
    foreach ($deliveries as $key => $delivery) {
        $payload = $delivery['notificationPayload'] ?? [];
        $sourceKey = (string)($payload['sourceKey']??'');
        if (str_starts_with($sourceKey,SEM_RELIABLE_PREFIX) || ($payload['source']??'')===SEM_RELIABLE_ALERT_SOURCE) {
            $index[$sourceKey][(string)($delivery['identityHash']??'')][$key] = $delivery;
        }
    }
    return $index;
}
/** A success on one platform must never hide an unresolved second platform. */
function sem_reliable_missing_platforms(array $routes, array $links): array {
    $expected = [];
    $delivered = [];
    foreach ($links as $identity => $link) {
        $platform = (string) $link['platform'];
        $expected[$platform] = true;
        foreach ($routes[$identity] ?? [] as $item) {
            if (($item['status'] ?? '') === 'delivered' && ($item['platform'] ?? '') === $platform) {
                $delivered[$platform] = true;
            }
        }
    }
    return array_keys(array_diff_key($expected, $delivered));
}
function sem_reliable_retryable(array $delivery, array $plan, int $now): bool {
    if (($delivery['status']??'')!=='failed') return false;
    if (!in_array((string)($delivery['reasonCode']??''),['MAX_ATTEMPTS','BOT_SEND_FAILED','SITE_UNAVAILABLE',''],true)) return false;
    $last = strtotime((string)($delivery['lastAttemptAt']??'')) ?: 0;
    $interval = 600;
    return $now < $plan['deadline']->getTimestamp() && $now-$last >= $interval;
}
function sem_reliable_payload(array $record): array {
    $meta = is_array($record['meta']??null)?$record['meta']:[];
    return ['id'=>(string)$record['id'],'source'=>(string)$record['source'],'sourceKey'=>(string)$record['sourceKey'],
        'title'=>(string)$record['title'],'body'=>(string)$record['body'],'tone'=>(string)$record['tone'],
        'important'=>notifications_record_is_important($record),'effectiveAt'=>notifications_record_effective_at($record),
        'meta'=>$meta,'ctaLabel'=>(string)($record['ctaLabel']??''),'ctaUrl'=>dent_bot_notification_absolute_cta((string)($record['ctaHref']??'')),'actions'=>[]];
}
/** The same locked durable store and same identity-derived delivery IDs as the bot claim API. */
function sem_reliable_reconcile(array &$store,array $plans,array $links,array $records,int $now): array {
    $index=sem_reliable_index($store['deliveries']);
    $stats=['queued'=>0,'retried'=>0,'canceled'=>0,'alreadyDelivered'=>0,'unlinked'=>0];
    foreach($index as $sourceKey=>$routes){
        if(!str_starts_with($sourceKey,SEM_RELIABLE_PREFIX))continue;
        foreach($routes as $items)foreach($items as $key=>$delivery){
            $status=(string)($delivery['status']??'');
            // Preserve all historical delivery/terminal evidence; never alter a live lease.
            $active=$plans[$sourceKey]??null;
            $routeActive=is_array($active)&&isset($links[$active['studentNumber']][(string)($delivery['identityHash']??'')]);
            if($routeActive||in_array($status,['delivered','failed'],true)||($status==='leased'&&(int)$delivery['leaseUntil']>$now))continue;
            $store['deliveries'][$key]['status']='failed';
            $store['deliveries'][$key]['leaseUntil']=0;
            $store['deliveries'][$key]['reasonCode']='SEMINAR_SUPERSEDED_OR_EXPIRED';
            $stats['canceled']++;
        }
    }
    foreach($plans as $key=>$plan){
        $routes=$links[$plan['studentNumber']]??[];
        if($routes===[]){$stats['unlinked']++;continue;}
        $seen=$index[$key]??[];
        $missingPlatforms=sem_reliable_missing_platforms($seen,$routes);
        if($missingPlatforms===[]){$stats['alreadyDelivered']++;continue;}
        foreach($routes as $identity=>$link){
            if(!in_array((string)$link['platform'],$missingPlatforms,true))continue;
            $items=$seen[$identity]??[];
            if($items!==[]){
                foreach($items as $deliveryKey=>$delivery){
                    if(!sem_reliable_retryable($delivery,$plan,$now))continue;
                    // Keep the original receipt ID: a send that succeeded but whose ACK
                    // failed will be reconciled by the bot without being sent twice.
                    $delivery['status']='pending';$delivery['attempts']=0;$delivery['leaseUntil']=0;$delivery['reasonCode']='';
                    $delivery['notificationPayload']['title']=$plan['candidate']['title'];
                    $delivery['notificationPayload']['body']=$plan['candidate']['body'];
                    $store['deliveries'][$deliveryKey]=$delivery;$stats['retried']++;
                }
                continue;
            }
            $record=$records[$key]??null;
            if(!is_array($record))continue;
            $notificationId=(string)$record['id'];
            $platform=(string)$link['platform'];
            $deliveryKey=dent_bot_notification_delivery_key($platform,(string)$identity,$notificationId);
            if(isset($store['deliveries'][$deliveryKey]))continue;
            $payload=sem_reliable_payload($record);
            $payload['title']=$plan['candidate']['title'];
            $payload['body']=$plan['candidate']['body'];
            $store['deliveries'][$deliveryKey]=[
                'deliveryId'=>dent_bot_notification_delivery_id($deliveryKey),'notificationId'=>$notificationId,'identityHash'=>(string)$identity,
                'platform'=>$platform,'platformUserIdEncrypted'=>$link['platformUserIdEncrypted'],'notificationPayload'=>$payload,
                'status'=>'pending','attempts'=>0,'leaseUntil'=>0,'lastAttemptAt'=>'','deliveredAt'=>'','reasonCode'=>''];
            $stats['queued']++;
        }
    }
    return $stats;
}
function sem_reliable_run(DateTimeImmutable $now,bool $dry):array {
    $now=$now->setTimezone(new DateTimeZone('Asia/Tehran'));
    $state=sem_read_store();
    $roster=sem_owner_roster($state);
    if($state['open']!==false||!sem_department_mode($state)||count($roster)!==47||count(sem_admin_rows($state))!==47)throw new RuntimeException('Unverified department roster');
    $plans=[];$all=[];$names=[];
    foreach($roster as $person){
        $id=(string)$person['studentNumber'];$names[$id]=$person['name'];
        foreach(dent_term7_seminar_final_public_rows($id) as $row){
            $p=sem_reliable_plan($row,$now);
            if($p!==null)$plans[$p['key']]=$p;
            $past=sem_reliable_plan($row,$now,true);
            if($past!==null)$all[$past['key']]=$past;
        }
    }
    $identityStore=dent_bot_identity_snapshot_optional();
    if(!is_array($identityStore))throw new RuntimeException('Identity store unavailable');
    $links=[];
    foreach($identityStore['links']??[] as $hash=>$link){
        if(!dent_bot_link_auth_complete($link))continue;
        $id=dent_normalize_student_number((string)$link['studentNumber']);
        $links[$id][$hash]=$link;
    }
    $index=dent_bot_persistence_read(dent_bot_notification_delivery_store_path(),dent_bot_notification_delivery_store_default(),
        'dent_bot_notification_delivery_store_normalize',static fn(array $s):array=>sem_reliable_index($s['deliveries']),'seminar-delivery-audit');
    $ownerAlerts=[];
    $slot=$now->format('H:i')>='21:30'?'evening':($now->format('H:i')>='07:20'&&$now->format('H:i')<'16:00'?'morning':'');
    if($slot!==''){
        foreach($all as $key=>$plan){
            $isRelevant=$slot==='morning' ? ($plan['phase']==='today'&&$plan['deadline']->format('Y-m-d')===$now->format('Y-m-d')&&$now>=$plan['at']->modify('+20 minutes'))
                : (isset($plans[$key])&&$plan['at']->format('Y-m-d')===$now->format('Y-m-d'));
            $studentLinks=$links[$plan['studentNumber']]??[];
            $missing=sem_reliable_missing_platforms($index[$key]??[],$studentLinks);
            if($isRelevant&&($studentLinks===[]||$missing!==[])){
                $labels=array_map(static fn(string $platform):string=>['telegram'=>'تلگرام','bale'=>'بله'][$platform]??'مسیر پیام‌رسان',$missing);
                $ownerAlerts[]=$names[$plan['studentNumber']].' | '.dent_to_fa_digits($plan['date']).' | '.($plan['candidate']['title']).' | '.($studentLinks===[]?'حساب متصل ندارد':implode('، ',$labels));
            }
        }
    }
    $alertKey='oral-seminar-owner:'.$now->format('Y-m-d').':'.$slot;
    if($ownerAlerts!==[]){
        $owners=array_values(array_filter(dent_load_user_store()['users']??[],static fn($u)=>is_array($u)&&dent_normalize_role((string)($u['role']??''),(string)($u['studentNumber']??''))==='owner'));
        if(count($owners)!==1)throw new RuntimeException('Owner identity ambiguous');
        $owner=$owners[0];$plans[$alertKey]=['key'=>$alertKey,'studentNumber'=>(string)$owner['studentNumber'],'phase'=>'owner','deadline'=>$now->modify('+1 day'),
            'candidate'=>['source'=>SEM_RELIABLE_ALERT_SOURCE,'sourceKey'=>$alertKey,'title'=>'⚠️ گزارش تحویل یادآوری ارائه‌ها','body'=>'تحویل موفق این یادآوری‌ها هنوز ثبت نشده است:'."\n\n".implode("\n",$ownerAlerts),'tone'=>'warn','meta'=>['important'=>true]]];
    }
    $records=[];$wouldCreate=0;
    foreach($plans as $key=>$plan){
        $studentLinks=$links[$plan['studentNumber']]??[];
        $missingPlatforms=sem_reliable_missing_platforms($index[$key]??[],$studentLinks);
        $missing=false;
        foreach($studentLinks as $identity=>$link)if(in_array((string)$link['platform'],$missingPlatforms,true)&&empty($index[$key][$identity])){$missing=true;break;}
        if(!$missing)continue;
        $wouldCreate++;
        if($dry)continue;
        $user=dent_get_user_record($plan['studentNumber']);
        if(!is_array($user))throw new RuntimeException('Canonical recipient missing');
        $result=notifications_ensure_user_candidate($user,$plan['candidate']);
        if(!is_array($result['record']??null))throw new RuntimeException('Could not create canonical seminar notification');
        $records[$key]=$result['record'];
    }
    $copy=['deliveries'=>[]];
    foreach($index as $routes)foreach($routes as $items)foreach($items as $k=>$v)$copy['deliveries'][$k]=$v;
    $stats=sem_reliable_reconcile($copy,$plans,$links,$records,$now->getTimestamp());
    // Avoid rewriting the shared 55 MB hot store on an idle reconciliation.
    if(!$dry&&($stats['queued']+$stats['retried']+$stats['canceled'])>0){
        $stats=dent_bot_notification_delivery_store_with_lock(static fn(array &$s):array=>sem_reliable_reconcile($s,$plans,$links,$records,$now->getTimestamp()),'seminar-delivery-reconciliation');
    }
    return ['dryRun'=>$dry,'clock'=>$now->format(DATE_ATOM),'roster'=>count($roster),'active'=>count($plans),'wouldCreate'=>$wouldCreate,'ownerAlerts'=>count($ownerAlerts),...$stats];
}
if(realpath((string)($_SERVER['SCRIPT_FILENAME']??''))===__FILE__){
    $dry=!in_array('--tick',$argv,true);
    $clock=new DateTimeImmutable('now',new DateTimeZone('Asia/Tehran'));
    foreach($argv as $arg)if(str_starts_with($arg,'--at=')){if(!$dry)throw new RuntimeException('Simulated clock is dry-run only');$clock=new DateTimeImmutable(substr($arg,5),new DateTimeZone('Asia/Tehran'));}
    echo json_encode(sem_reliable_run($clock,$dry),JSON_UNESCAPED_UNICODE|JSON_UNESCAPED_SLASHES|JSON_THROW_ON_ERROR),PHP_EOL;
}
