<?php
declare(strict_types=1);
// Isolated regression test: no live users, credentials, or persistent outbox.
function dent_term7_seminar_gregorian_dates(): array { return []; }
function dent_bot_notification_delivery_key(string $platform, string $identity, string $notificationId): string {
    return $platform.':'.$identity.':'.$notificationId;
}
require_once __DIR__.'/../ops/site-vps/seminar-reliable-reminders.php';

function check(bool $result, string $label): void {
    if (!$result) throw new RuntimeException($label);
    echo 'PASS: '.$label.PHP_EOL;
}
$now = 1800000000;
$key = SEM_RELIABLE_PREFIX.'test:date:week';
$links = ['student'=>['tg'=>['platform'=>'telegram'],'ba'=>['platform'=>'bale']]];
$payload = ['sourceKey'=>$key];
$store = ['deliveries'=>[
    'tg-receipt'=>['identityHash'=>'tg','platform'=>'telegram','status'=>'failed','reasonCode'=>'BOT_SEND_FAILED',
        'lastAttemptAt'=>gmdate(DATE_ATOM,$now-601),'notificationPayload'=>$payload,'attempts'=>5,'leaseUntil'=>0],
    'ba-receipt'=>['identityHash'=>'ba','platform'=>'bale','status'=>'delivered','notificationPayload'=>$payload],
]];
$plans = [$key=>['studentNumber'=>'student','phase'=>'week','deadline'=>new DateTimeImmutable('@'.($now+3600)),
    'candidate'=>['title'=>'test','body'=>'test']]];
$index = sem_reliable_index($store['deliveries']);
check(sem_reliable_missing_platforms($index[$key],$links['student'])===['telegram'],'Bale success does not mask Telegram failure');
$original = $store['deliveries']['ba-receipt'];
$stats = sem_reliable_reconcile($store,$plans,$links,[],$now);
check($stats['retried']===1 && $store['deliveries']['tg-receipt']['status']==='pending','Failed Telegram receipt retried without waiting an hour');
check($store['deliveries']['ba-receipt']===$original,'Successful Bale receipt is not resent or modified');
$stats = sem_reliable_reconcile($store,$plans,$links,[],$now);
check($stats['retried']===0,'Pending retry is idempotent');
$store['deliveries']['tg-receipt']['status']='delivered';
$stats = sem_reliable_reconcile($store,$plans,$links,[],$now);
check($stats['alreadyDelivered']===1,'Only both platforms complete the dual-platform reminder');
check(sem_reliable_missing_platforms($index[$key],['other'=>['platform'=>'bale']])===['bale'],'Stale account delivery cannot satisfy current account');
$expired=$plans[$key];$expired['deadline']=new DateTimeImmutable('@'.$now);
check(!sem_reliable_retryable(['status'=>'failed','reasonCode'=>'BOT_SEND_FAILED','lastAttemptAt'=>gmdate(DATE_ATOM,$now-601)],$expired,$now),'No retry after presentation start');
