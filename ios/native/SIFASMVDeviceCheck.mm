#include "SIFASMVExportCapabilities.h"
#if defined(SIFAS_MV_PLAYCOVER)
#import "SIFASMVDeviceCheck.h"
#import "SIFASMVExportBindings.h"
#import "SIFASMVExportSession.h"
#include "SIFASMVDeviceCheckFiles.hpp"
#include "SIFASMVStageSlots.hpp"
#include "SIFASHomePair.hpp"
#import <AudioToolbox/AudioToolbox.h>
#include <fcntl.h>
#include <mutex>
#if defined(SIFAS_STANDALONE)
#import "SIFACRuntimeSync.h"
#define ElichikaHostShowGame SIFASMVStandaloneShowGame
#define ElichikaHostPresenter SIFASMVStandalonePresenter
#else
#import "ElichikaHost.h"
#import "ElichikaServerABI.h"
#endif
#import "SIFASMVExportLog.h"

using namespace elichika::check;

static NSString *ELMVCheckText(Say say) {
    switch (say) {
    case Say::None: case Say::Count: break;
    case Say::Title: return ELMVText(@"Device check",@"기기 점검",@"端末チェック");
    case Say::Start: return ELMVText(@"Start",@"시작",@"開始");
    case Say::Close: return ELMVText(@"Close",@"닫기",@"閉じる");
    case Say::Cancel: return ELMVText(@"Cancel",@"취소",@"キャンセル");
    case Say::Share: return ELMVText(@"Share the report",@"보고서 공유",@"レポートを共有");
    case Say::ShareLast: return ELMVText(@"Share the last report",@"지난 보고서 공유",@"前回のレポートを共有");
    case Say::StepInformation: return ELMVText(@"App and device",@"앱과 기기 정보",@"アプリと端末の情報");
    case Say::StepLoadedMV: return ELMVText(@"SIFAC song and stage",@"SIFAC 곡과 무대",@"SIFACの楽曲とステージ");
    case Say::StepPlayback: return ELMVText(@"MV playback",@"MV 재생",@"MVの再生");
    case Say::StepMP4: return ELMVText(@"MP4 export",@"MP4 내보내기",@"MP4書き出し");
    case Say::StepSwitch: return ELMVText(@"Switching apps",@"다른 앱에 다녀오기",@"アプリの切り替え");
    case Say::StepStock: return ELMVText(@"Ordinary song",@"일반 곡 MV",@"通常の楽曲");
    case Say::StepRepeat: return ELMVText(@"Opening the MVs again",@"MV 다시 열기",@"MVを開き直す");
    case Say::Passed: return ELMVText(@"passed",@"통과",@"問題なし");
    case Say::Failed: return ELMVText(@"failed",@"실패",@"失敗");
    case Say::NotChecked: return ELMVText(@"not checked",@"확인 안 함",@"未確認");
    case Say::IntroWhat: return ELMVText(@"The app plays this MV, makes a 30-second MP4 of it and opens it again a few times. This takes about 5 minutes.",@"앱이 이 MV를 재생하고, 30초짜리 MP4를 만들고, 몇 번 다시 열어 봅니다. 약 5분 걸립니다.",@"アプリがこのMVを再生し、30秒のMP4を作り、何度か開き直します。約5分かかります。");
    case Say::IntroSwitch: return ELMVText(@"While the MP4 is made, the screen asks you to switch to another app once and come back.",@"MP4를 만드는 동안 화면에 안내가 나오면 다른 앱으로 한 번 갔다가 돌아오세요.",@"MP4の作成中に案内が出たら、一度ほかのアプリに切り替えてから戻ってください。");
    case Say::IntroStock: return ELMVText(@"Then it asks you to open the MV of any ordinary song with its usual stage. The rest runs by itself.",@"그다음 일반 곡의 MV를 원래 무대로 하나 열어 달라고 합니다. 나머지는 저절로 진행됩니다.",@"そのあと、通常の楽曲のMVを元のステージのままどれか一つ開くよう案内します。残りは自動で進みます。");
    case Say::IntroEnd: return ELMVText(@"At the end you get the result and one file to send. Keep the game open until then.",@"끝나면 결과와 보낼 파일 하나가 나옵니다. 그때까지 게임을 닫지 마세요.",@"終わると、結果と送るためのファイルが一つ表示されます。それまでゲームを閉じないでください。");
    case Say::IntroMac: return ELMVText(@"Keep the game window in front until the check is over.",@"점검이 끝날 때까지 게임 창을 맨 앞에 두세요.",@"チェックが終わるまで、ゲームのウインドウを一番手前にしておいてください。");
    case Say::NoMV: return ELMVText(@"Open the MV of a SIFAC song first. When the stage is visible, choose Device check again.",@"먼저 SIFAC 곡의 MV를 여세요. 무대가 보이면 기기 점검을 다시 누르세요.",@"先にSIFAC楽曲のMVを開いてください。ステージが表示されたら、もう一度「端末チェック」を選んでください。");
    case Say::OrdinaryMV: return ELMVText(@"This MV is not a SIFAC song. Open the MV of a SIFAC song and choose Device check again.",@"이 MV는 SIFAC 곡이 아닙니다. SIFAC 곡의 MV를 열고 기기 점검을 다시 누르세요.",@"このMVはSIFACの楽曲ではありません。SIFAC楽曲のMVを開いて、もう一度「端末チェック」を選んでください。");
    case Say::ReopenMV: return ELMVText(@"The settings of this MV cannot be read. Leave it, open it again from the MV menu and choose Device check again.",@"이 MV의 설정을 읽을 수 없습니다. MV에서 나간 뒤 MV 메뉴에서 다시 열고 기기 점검을 다시 누르세요.",@"このMVの設定を読み取れません。MVを終了してMVメニューから開き直し、もう一度「端末チェック」を選んでください。");
    case Say::Working: return ELMVText(@"The check is running. There is nothing to do now.",@"점검 중입니다. 지금은 할 일이 없습니다.",@"チェック中です。今は操作の必要はありません。");
    case Say::AskSwitch: return ELMVText(@"Switch to another app now, wait a few seconds and come back.",@"지금 다른 앱으로 갔다가 몇 초 뒤에 돌아오세요.",@"今、ほかのアプリに切り替えて、数秒後に戻ってきてください。");
    case Say::SwitchThanks: return ELMVText(@"Thank you. The MP4 continues.",@"감사합니다. MP4를 이어서 만듭니다.",@"ありがとうございます。MP4の作成を続けます。");
    case Say::AskStock: return ELMVText(@"Open the MV of any ordinary song with its usual stage now. The check goes on by itself.",@"이제 일반 곡의 MV를 원래 무대로 하나 여세요. 점검은 저절로 이어집니다.",@"通常の楽曲のMVを、元のステージのままどれか一つ開いてください。チェックは自動で続きます。");
    case Say::AskStockStage: return ELMVText(@"This song is on a SIFAC stage. Open an ordinary song with its usual stage.",@"이 곡은 SIFAC 무대로 열려 있습니다. 일반 곡을 원래 무대로 여세요.",@"この楽曲はSIFACのステージで開かれています。通常の楽曲を元のステージで開いてください。");
    case Say::CancelWaits: return ELMVText(@"Cancelled. Please wait until the MV has finished opening.",@"취소했습니다. 열리고 있는 MV가 다 열릴 때까지 잠시 기다려 주세요.",@"キャンセルしました。開いている途中のMVが開き終わるまでお待ちください。");
    case Say::Finishing: return ELMVText(@"Writing the report…",@"보고서를 만드는 중…",@"レポートを作成中…");
    case Say::AllPassed: return ELMVText(@"The check found no problem.",@"점검에서 문제를 찾지 못했습니다.",@"問題は見つかりませんでした。");
    case Say::SomeOpen: return ELMVText(@"No problem was found, but not everything was checked.",@"문제는 찾지 못했지만, 확인하지 못한 항목이 있습니다.",@"問題は見つかりませんでしたが、確認できなかった項目があります。");
    case Say::SomeFailed: return ELMVText(@"The check found a problem. Please send the report.",@"문제가 발견되었습니다. 보고서를 보내 주세요.",@"問題が見つかりました。レポートを送ってください。");
    case Say::Stopped: return ELMVText(@"The last device check stopped in step %@ of %@ (%@).",@"지난 기기 점검이 %@/%@단계(%@)에서 멈췄습니다.",@"前回の端末チェックは%@/%@番目の項目（%@）で止まりました。");
    case Say::StoppedMemory: return ELMVText(@"The game last used %@ MB of memory and had %@ MB left.",@"마지막으로 메모리를 %@ MB 썼고 %@ MB가 남아 있었습니다.",@"最後のメモリ使用量は%@ MB、残りは%@ MBでした。");
    case Say::StoppedMemoryMac: return ELMVText(@"The game last used %@ MB of memory. How much was left is not known.",@"마지막으로 메모리를 %@ MB 썼습니다. 얼마나 남아 있었는지는 알 수 없습니다.",@"最後のメモリ使用量は%@ MBでした。残りの量はわかりません。");
    case Say::StoppedUnknown: return ELMVText(@"The app cannot tell whether iOS ended the game, it crashed or it was closed by hand.",@"iOS가 종료했는지, 오류로 꺼졌는지, 직접 닫았는지는 앱에서 구분할 수 없습니다.",@"iOSが終了させたのか、エラーで落ちたのか、手動で閉じたのかは、アプリでは区別できません。");
    case Say::StoppedUnreadable: return ELMVText(@"The last device check was cut off. Another version of the app wrote its data, so there is no report. Please run the check again.",@"지난 기기 점검이 중간에 끊겼습니다. 다른 버전의 앱이 남긴 기록이라 보고서를 만들 수 없습니다. 점검을 다시 해 주세요.",@"前回の端末チェックは途中で止まりました。別のバージョンのアプリの記録のため、レポートを作れません。もう一度チェックしてください。");
    case Say::InstalledOrdinary: return ELMVText(@"Installed as an ordinary app",@"일반 앱으로 설치됨",@"通常のアプリとしてインストール");
    case Say::InstalledLiveContainer: return ELMVText(@"Runs inside LiveContainer",@"LiveContainer 안에서 실행 중",@"LiveContainer内で実行中");
    case Say::PeakMemory: return ELMVText(@"Most memory used: %@ MB. Least left: %@ MB.",@"최대 메모리 사용량 %@ MB, 가장 적게 남은 양 %@ MB",@"最大メモリ使用量%@ MB、残りの最小%@ MB");
    case Say::PeakMemoryMac: return ELMVText(@"Most memory used: %@ MB. The limit is not known here; a Mac has none.",@"최대 메모리 사용량 %@ MB. 제한은 여기서 알 수 없습니다(Mac에는 제한이 없습니다).",@"最大メモリ使用量%@ MB。上限はここではわかりません（Macには上限がありません）。");
    case Say::MemoryRounds: return ELMVText(@"Memory after each MV, SIFAC / ordinary: %@ MB",@"MV를 열 때마다 잰 메모리(SIFAC / 일반): %@ MB",@"MVを開くたびのメモリ（SIFAC / 通常）: %@ MB");
    case Say::PlaybackNumbers: return ELMVText(@"%@ frames per second, longest frame %@ ms",@"초당 %@프레임, 가장 긴 프레임 %@ ms",@"毎秒%@フレーム、最長のフレーム%@ ms");
    case Say::MP4Place: return ELMVText(@"MP4 in this app's folder: %@",@"이 앱 폴더의 MP4: %@",@"このアプリのフォルダー内のMP4: %@");
    case Say::ReportPlace: return ELMVText(@"Report in this app's folder: %@",@"이 앱 폴더의 보고서: %@",@"このアプリのフォルダー内のレポート: %@");
    case Say::ReportFailed: return ELMVText(@"The report could not be saved. Check the free space.",@"보고서를 저장하지 못했습니다. 남은 저장 공간을 확인하세요.",@"レポートを保存できませんでした。空き容量を確認してください。");
    case Say::BindingsRejected: return ELMVText(@"This game version does not match the app's MV functions.",@"게임 버전이 앱의 MV 기능과 맞지 않습니다.",@"このゲームのバージョンはアプリのMV機能と一致しません。");
    case Say::NeedsBindings: return ELMVText(@"Not possible with this game version.",@"이 게임 버전에서는 확인할 수 없습니다.",@"このゲームのバージョンでは確認できません。");
    case Say::NeedsMV: return ELMVText(@"The SIFAC MV was not available.",@"SIFAC MV를 쓸 수 없었습니다.",@"SIFACのMVを使用できませんでした。");
    case Say::MVNotReady: return ELMVText(@"The MV was not ready in time.",@"MV가 제시간에 준비되지 않았습니다.",@"時間内にMVの準備ができませんでした。");
    case Say::NoRenderer: return ELMVText(@"This build contains no SIFAC stage effects.",@"이 빌드에는 SIFAC 무대 효과가 들어 있지 않습니다.",@"このビルドにはSIFACのステージ演出が含まれていません。");
    case Say::NotBound: return ELMVText(@"The SIFAC stage effects did not start.",@"SIFAC 무대 효과가 시작되지 않았습니다.",@"SIFACのステージ演出が始まりませんでした。");
    case Say::StateUnknown: return ELMVText(@"The state of the SIFAC effects could not be read.",@"SIFAC 효과의 상태를 읽지 못했습니다.",@"SIFACの演出の状態を読み取れませんでした。");
    case Say::MVDidNotOpen: return ELMVText(@"The game did not open the MV.",@"게임이 MV를 열지 못했습니다.",@"ゲームがMVを開けませんでした。");
    case Say::SongDidNotMove: return ELMVText(@"The song did not keep playing.",@"곡이 계속 재생되지 않았습니다.",@"楽曲の再生が続きませんでした。");
    case Say::EffectsStopped: return ELMVText(@"The SIFAC effects stopped while the MV was playing.",@"MV 재생 중에 SIFAC 효과가 멈췄습니다.",@"MVの再生中にSIFACの演出が止まりました。");
    case Say::TooFewFrames: return ELMVText(@"The song played, but the picture hardly moved.",@"곡은 재생되었지만 화면이 거의 움직이지 않았습니다.",@"楽曲は再生されましたが、画面がほとんど動きませんでした。");
    case Say::ExportFailed: return ELMVText(@"The MP4 was not finished.",@"MP4를 완성하지 못했습니다.",@"MP4を完成できませんでした。");
    case Say::TookTooLong: return ELMVText(@"This took too long.",@"시간이 너무 오래 걸렸습니다.",@"時間がかかりすぎました。");
    case Say::NotRestored: return ELMVText(@"The MV was not put back as it was after the MP4.",@"MP4를 만든 뒤 MV가 원래 상태로 돌아오지 않았습니다.",@"MP4の作成後、MVが元の状態に戻りませんでした。");
    case Say::MP4Effects: return ELMVText(@"SIFAC effects are missing in the MP4.",@"MP4에 SIFAC 효과가 빠져 있습니다.",@"MP4にSIFACの演出が入っていません。");
    case Say::PicturesMissing: return ELMVText(@"The MP4 could not be read.",@"MP4를 읽지 못했습니다.",@"MP4を読み取れませんでした。");
    case Say::PicturesEmpty: return ELMVText(@"The MP4 shows no picture.",@"MP4 화면이 비어 있습니다.",@"MP4に何も映っていません。");
    case Say::PicturesFrozen: return ELMVText(@"The MP4 shows the same picture all the time.",@"MP4 화면이 처음부터 끝까지 똑같습니다.",@"MP4の映像が最初から最後まで同じです。");
    case Say::PictureEmpty: return ELMVText(@"One of the three pictures of the MP4 is empty. Please have a look at the MP4.",@"MP4에서 뽑은 그림 세 장 가운데 한 장이 비어 있습니다. MP4를 직접 확인해 주세요.",@"MP4から取り出した3枚の画像のうち1枚に何も映っていません。MP4を確認してください。");
    case Say::SwitchOnMac: return ELMVText(@"Not needed on a Mac.",@"Mac에서는 필요 없습니다.",@"Macでは不要です。");
    case Say::SwitchNotDone: return ELMVText(@"The app was not switched while the MP4 was made.",@"MP4를 만드는 동안 앱을 바꾸지 않았습니다.",@"MP4の作成中にアプリが切り替えられませんでした。");
    case Say::SwitchNoMP4: return ELMVText(@"There was no MP4 to check this with.",@"확인에 쓸 MP4가 없었습니다.",@"確認に使うMP4がありませんでした。");
    case Say::SwitchDidNotContinue: return ELMVText(@"The MP4 did not continue after the return.",@"돌아온 뒤 MP4가 이어지지 않았습니다.",@"戻ったあと、MP4の作成が続きませんでした。");
    case Say::SwitchRestarted: return ELMVText(@"The app was away for long, so the MP4 started again. That is intended.",@"앱을 오래 떠나 있어 MP4를 처음부터 다시 만들었습니다. 정상 동작입니다.",@"長く離れていたため、MP4を最初から作り直しました。正常な動作です。");
    case Say::StockNotOpened: return ELMVText(@"No ordinary MV was opened.",@"일반 곡 MV를 열지 않았습니다.",@"通常の楽曲のMVが開かれませんでした。");
    case Say::StockOnStage: return ELMVText(@"Only an ordinary song on a SIFAC stage was opened.",@"일반 곡을 SIFAC 무대로만 열었습니다.",@"通常の楽曲がSIFACのステージでのみ開かれました。");
    case Say::SIFACRemained: return ELMVText(@"SIFAC effects were still there in the ordinary MV.",@"일반 곡 MV에 SIFAC 효과가 남아 있었습니다.",@"通常の楽曲のMVにSIFACの演出が残っていました。");
    case Say::OnlyFirst: return ELMVText(@"Only the SIFAC MV was opened again.",@"SIFAC MV만 다시 열어 보았습니다.",@"SIFACのMVだけを開き直しました。");
    case Say::NoMVOpen: return ELMVText(@"No MV was open any more, so none was opened again.",@"열려 있는 MV가 없어서 다시 열지 않았습니다.",@"MVが開かれていなかったため、開き直しませんでした。");
    case Say::NeedsRestart: return ELMVText(@"The game has to be restarted before this can be checked.",@"게임을 다시 시작해야 확인할 수 있습니다.",@"確認するにはゲームの再起動が必要です。");
    case Say::Cancelled: return ELMVText(@"The check was cancelled.",@"점검을 취소했습니다.",@"チェックをキャンセルしました。");
    case Say::AppEnded: return ELMVText(@"The game ended during this step.",@"이 단계에서 게임이 꺼졌습니다.",@"この項目の途中でゲームが終了しました。");
    case Say::NotReached: return ELMVText(@"The check ended before this step.",@"이 단계 전에 점검이 끝났습니다.",@"この項目の前にチェックが終わりました。");
    }
    return @"";
}
static const Words ELMVCheckWords=[](Say say) { return ELMVBytes(ELMVCheckText(say)); };

// Over the game: a form with buttons, or a small card while the check runs.
@interface SIFASMVCheckPanel : UIView
@property(nonatomic) BOOL passesTouches; // The card stays, everything else goes to the game.
@property(nonatomic,strong) UILabel *cardText;
@property(nonatomic,copy) NSArray<void (^)(UIView *)> *actions;
- (void)showForm:(NSString *)title text:(NSString *)text buttons:(NSArray<NSString *> *)titles actions:(NSArray<void (^)(UIView *)> *)actions;
- (void)showForm:(NSString *)title text:(NSString *)text buttons:(NSArray<NSString *> *)titles actions:(NSArray<void (^)(UIView *)> *)actions pictures:(NSArray<NSNumber *> *)numbers;
- (void)showCardWithButton:(NSString *)title action:(void (^)(UIView *))action;
@end
@implementation SIFASMVCheckPanel
- (UIView *)hitTest:(CGPoint)point withEvent:(UIEvent *)event {
    UIView *view=[super hitTest:point withEvent:event];
    return view==self && self.passesTouches ? nil : view;
}
- (UIStackView *)stackIn:(UIView *)parent {
    for (UIView *view in self.subviews) [view removeFromSuperview];
    self.cardText=nil; self.passesTouches=NO;
    parent.translatesAutoresizingMaskIntoConstraints=NO; [self addSubview:parent];
    UIStackView *stack=[UIStackView new]; stack.axis=UILayoutConstraintAxisVertical; stack.spacing=10;
    stack.translatesAutoresizingMaskIntoConstraints=NO; [parent addSubview:stack];
    return stack;
}
- (UILabel *)label:(NSString *)text style:(UIFontTextStyle)style stack:(UIStackView *)stack {
    UILabel *label=[UILabel new]; label.text=text; label.textColor=UIColor.whiteColor; label.numberOfLines=0;
    label.font=[UIFont preferredFontForTextStyle:style]; [stack addArrangedSubview:label]; return label;
}
- (void)buttons:(NSArray<NSString *> *)titles stack:(UIStackView *)stack pictures:(NSArray<NSNumber *> *)numbers {
    [titles enumerateObjectsUsingBlock:^(NSString *title, NSUInteger index, __unused BOOL *stop) {
        UIButton *button=[UIButton buttonWithType:UIButtonTypeSystem]; [button setTitle:title forState:UIControlStateNormal];
        button.backgroundColor=UIColor.whiteColor; button.layer.cornerRadius=5; button.tag=NSInteger(index);
        [button.heightAnchor constraintGreaterThanOrEqualToConstant:36].active=YES;
        [button addTarget:self action:@selector(press:) forControlEvents:UIControlEventTouchUpInside];
        int number=index<numbers.count ? numbers[index].intValue : 0;
        NSData *png=number>0 ? SIFASMVBindingsStagePicture(number) : nil;
        UIImage *picture=png ? [UIImage imageWithData:png] : nil;
        if (!picture) {
            if (numbers)button.titleLabel.numberOfLines=0;
            [stack addArrangedSubview:button];return;
        }
        UIImageView *thumb=[[UIImageView alloc] initWithImage:picture];
        thumb.contentMode=UIViewContentModeScaleAspectFit;
        thumb.isAccessibilityElement=NO;
        [thumb.widthAnchor constraintEqualToConstant:88].active=YES;
        [thumb.heightAnchor constraintEqualToConstant:50].active=YES;
        button.titleLabel.numberOfLines=0;
        button.titleLabel.textAlignment=NSTextAlignmentCenter;
        UIStackView *row=[[UIStackView alloc] initWithArrangedSubviews:@[thumb,button]];
        row.spacing=8;
        row.alignment=UIStackViewAlignmentCenter;
        [stack addArrangedSubview:row];
    }];
}
- (void)press:(UIButton *)sender { if (NSUInteger(sender.tag)<self.actions.count) self.actions[NSUInteger(sender.tag)](sender); }
- (void)showForm:(NSString *)title text:(NSString *)text buttons:(NSArray<NSString *> *)titles actions:(NSArray<void (^)(UIView *)> *)actions {
    [self showForm:title text:text buttons:titles actions:actions pictures:nil];
}
- (void)showForm:(NSString *)title text:(NSString *)text buttons:(NSArray<NSString *> *)titles actions:(NSArray<void (^)(UIView *)> *)actions pictures:(NSArray<NSNumber *> *)numbers {
    UIScrollView *scroll=[UIScrollView new];
    UIStackView *stack=[self stackIn:scroll];
    self.backgroundColor=[UIColor.blackColor colorWithAlphaComponent:.88]; self.actions=actions;
    NSLayoutConstraint *width=[scroll.widthAnchor constraintEqualToAnchor:self.widthAnchor constant:-32]; width.priority=UILayoutPriorityDefaultHigh;
    [NSLayoutConstraint activateConstraints:@[width,
        [scroll.widthAnchor constraintLessThanOrEqualToConstant:600],[scroll.centerXAnchor constraintEqualToAnchor:self.centerXAnchor],
        [scroll.topAnchor constraintEqualToAnchor:self.safeAreaLayoutGuide.topAnchor constant:16],
        [scroll.bottomAnchor constraintEqualToAnchor:self.safeAreaLayoutGuide.bottomAnchor constant:-16],
        [stack.topAnchor constraintEqualToAnchor:scroll.contentLayoutGuide.topAnchor],
        [stack.bottomAnchor constraintEqualToAnchor:scroll.contentLayoutGuide.bottomAnchor],
        [stack.leadingAnchor constraintEqualToAnchor:scroll.contentLayoutGuide.leadingAnchor],
        [stack.trailingAnchor constraintEqualToAnchor:scroll.contentLayoutGuide.trailingAnchor],
        [stack.widthAnchor constraintEqualToAnchor:scroll.frameLayoutGuide.widthAnchor]]];
    [self label:title style:UIFontTextStyleHeadline stack:stack];
    [self label:text style:UIFontTextStyleBody stack:stack];
    [self buttons:titles stack:stack pictures:numbers];
}
- (void)showCardWithButton:(NSString *)title action:(void (^)(UIView *))action {
    UIView *card=[UIView new];
    UIStackView *stack=[self stackIn:card];
    self.backgroundColor=UIColor.clearColor; self.actions=@[action];
    card.backgroundColor=[UIColor.blackColor colorWithAlphaComponent:.85]; card.layer.cornerRadius=8;
    [NSLayoutConstraint activateConstraints:@[
        [card.centerXAnchor constraintEqualToAnchor:self.centerXAnchor],
        [card.bottomAnchor constraintEqualToAnchor:self.safeAreaLayoutGuide.bottomAnchor constant:-8],
        [card.widthAnchor constraintLessThanOrEqualToAnchor:self.widthAnchor constant:-32],
        [card.widthAnchor constraintLessThanOrEqualToConstant:560],
        [stack.topAnchor constraintEqualToAnchor:card.topAnchor constant:10],[stack.bottomAnchor constraintEqualToAnchor:card.bottomAnchor constant:-10],
        [stack.leadingAnchor constraintEqualToAnchor:card.leadingAnchor constant:14],[stack.trailingAnchor constraintEqualToAnchor:card.trailingAnchor constant:-14]]];
    self.cardText=[self label:@"" style:UIFontTextStyleSubheadline stack:stack];
    self.cardText.textAlignment=NSTextAlignmentCenter;
    [self buttons:@[title] stack:stack pictures:nil];
}
@end

static NSString *slotText(NSString *,NSString *,NSString *,NSString *);
static NSString *syncedStageName(int);
static NSString *stageWarning(int,int);

static UIColor *stageInk() { return [UIColor colorWithRed:.21 green:.21 blue:.30 alpha:1]; }
static UIColor *stageGold() { return [UIColor colorWithRed:1 green:.67 blue:.12 alpha:1]; }
static UIImage *stagePhoto(int n) {
    if(n<=0)return nil;
    static NSCache<NSNumber*,UIImage*> *cache;
    if(!cache){cache=[NSCache new];cache.countLimit=32;}
    UIImage *photo=[cache objectForKey:@(n)];
    if(!photo){
        NSData *data=SIFASMVBindingsStagePicture(n);
        if(data)photo=[UIImage imageWithData:data];
        if(photo)[cache setObject:photo forKey:@(n)];
    }
    return photo;
}

@interface ELStageTile : UIButton
@property(nonatomic,strong) UIImageView *photo;
@property(nonatomic,strong) UILabel *caption;
@property(nonatomic,strong) UILabel *badge;
@property(nonatomic) BOOL slotTile;
@end
@implementation ELStageTile
- (instancetype)initWithFrame:(CGRect)frame {
    if((self=[super initWithFrame:frame])){
        self.clipsToBounds=YES;self.layer.cornerRadius=9;
        self.backgroundColor=UIColor.whiteColor;
        _photo=[UIImageView new];_photo.contentMode=UIViewContentModeScaleAspectFill;_photo.clipsToBounds=YES;
        _photo.backgroundColor=[UIColor colorWithWhite:.89 alpha:1];
        _caption=[UILabel new];_caption.textAlignment=NSTextAlignmentCenter;
        _caption.textColor=stageInk();_caption.numberOfLines=2;_caption.adjustsFontSizeToFitWidth=YES;_caption.minimumScaleFactor=.7;
        _badge=[UILabel new];_badge.textColor=UIColor.whiteColor;_badge.backgroundColor=[UIColor colorWithWhite:.08 alpha:.78];
        _badge.font=[UIFont boldSystemFontOfSize:12];_badge.textAlignment=NSTextAlignmentCenter;_badge.layer.cornerRadius=4;_badge.clipsToBounds=YES;
        [self addSubview:_photo];[self addSubview:_caption];[self addSubview:_badge];
    }
    return self;
}
- (void)layoutSubviews {
    [super layoutSubviews];
    CGFloat w=self.bounds.size.width,h=self.bounds.size.height;
    CGFloat band=_slotTile?MIN(80,w*.42):h-42;
    _photo.frame=_slotTile?CGRectMake(0,0,band,h):CGRectMake(0,0,w,band);
    _caption.frame=_slotTile?CGRectMake(band+3,0,w-band-6,h):CGRectMake(4,band,w-8,h-band);
    _caption.font=[UIFont boldSystemFontOfSize:w<172?13:16];
    _badge.frame=CGRectMake(6,6,MIN(w-12,[_badge sizeThatFits:CGSizeMake(w,24)].width+14),22);
}
- (void)setHighlighted:(BOOL)value { [super setHighlighted:value];self.alpha=value?.70:1; }
@end

@interface ELStageChooser : UIView <NSURLSessionTaskDelegate>
@property(nonatomic,strong) UIView *card;
@property(nonatomic,strong) UILabel *heading,*statusText;
@property(nonatomic,strong) UIButton *dismissButton,*resetButton;
@property(nonatomic,strong) UISegmentedControl *mode;
@property(nonatomic,strong) UIScrollView *grid;
@property(nonatomic,strong) NSMutableArray<ELStageTile *> *slots,*choices;
@property(nonatomic,copy) NSDictionary *state,*options;
@property(nonatomic,copy) NSArray<NSNumber*> *server;
@property(nonatomic,copy) BOOL (^busy)(void);
@property(nonatomic) BOOL saving;
@property(nonatomic) NSInteger generation;
- (void)open:(NSDictionary *)state;
@end
static __weak ELStageChooser *previousChooser;
static UIWindow *formationWindow(void) {
#if defined(SIFAS_STANDALONE)
    return ElichikaHostPresenter().viewIfLoaded.window;
#else
    return ElichikaFormationWindow();
#endif
}
@implementation ELStageChooser
- (void)close { if(!_saving){++_generation;[self removeFromSuperview];} }
- (void)touchesEnded:(NSSet<UITouch*>*)touches withEvent:(UIEvent*)event {
    if(touches.anyObject.view==self)[self close];else [super touchesEnded:touches withEvent:event];
}
- (UIButton *)control:(NSString *)text action:(SEL)action {
    UIButton *button=[UIButton buttonWithType:UIButtonTypeSystem];
    button.titleLabel.font=[UIFont boldSystemFontOfSize:15];button.titleLabel.adjustsFontSizeToFitWidth=YES;
    [button setTitle:text forState:UIControlStateNormal];[button setTitleColor:stageInk() forState:UIControlStateNormal];
    [button addTarget:self action:action forControlEvents:UIControlEventTouchUpInside];[_card addSubview:button];return button;
}
- (instancetype)initWithFrame:(CGRect)frame {
    if((self=[super initWithFrame:frame])){
        self.autoresizingMask=UIViewAutoresizingFlexibleWidth|UIViewAutoresizingFlexibleHeight;
        self.backgroundColor=[UIColor colorWithWhite:.04 alpha:.56];self.accessibilityViewIsModal=YES;
        _card=[UIView new];_card.backgroundColor=[UIColor colorWithRed:.96 green:.96 blue:.99 alpha:1];
        _card.layer.cornerRadius=16;[self addSubview:_card];
        _heading=[UILabel new];_heading.font=[UIFont boldSystemFontOfSize:22];_heading.textColor=stageInk();
        _heading.adjustsFontSizeToFitWidth=YES;[_card addSubview:_heading];
        _statusText=[UILabel new];_statusText.font=[UIFont systemFontOfSize:14 weight:UIFontWeightMedium];
        _statusText.adjustsFontSizeToFitWidth=YES;_statusText.minimumScaleFactor=.75;_statusText.textColor=stageInk();[_card addSubview:_statusText];
        _dismissButton=[self control:slotText(@"Close",@"닫기",@"閉じる",@"關閉") action:@selector(close)];
        _resetButton=[self control:slotText(@"Restore slot",@"이 칸 초기화",@"この枠をリセット",@"重設此欄位") action:@selector(resetSlot)];
        _mode=[[UISegmentedControl alloc] initWithItems:@[slotText(@"Save to server",@"서버에 저장",@"サーバーに保存",@"儲存到伺服器"),
            slotText(@"Next play only",@"다음 재생만",@"次の再生のみ",@"只限下次播放")]];
        _mode.selectedSegmentIndex=0;_mode.selectedSegmentTintColor=stageGold();
        [_mode setTitleTextAttributes:@{NSForegroundColorAttributeName:stageInk(),NSFontAttributeName:[UIFont boldSystemFontOfSize:14]} forState:UIControlStateNormal];
        [_mode addTarget:self action:@selector(refresh) forControlEvents:UIControlEventValueChanged];[_card addSubview:_mode];
        _grid=[UIScrollView new];_grid.alwaysBounceVertical=YES;[_card addSubview:_grid];
        _slots=[NSMutableArray array];_choices=[NSMutableArray array];
    }
    return self;
}
- (void)layoutSubviews {
    [super layoutSubviews];CGRect safe=UIEdgeInsetsInsetRect(self.bounds,self.safeAreaInsets);
    CGFloat w=MIN(1120,safe.size.width-20),h=MIN(830,safe.size.height-16);
    _card.frame=CGRectMake(CGRectGetMidX(safe)-w/2,CGRectGetMidY(safe)-h/2,w,h);
    BOOL compact=h<490; CGFloat pad=compact?10:18,gap=compact?6:12;
    CGFloat width=w-2*pad,top=compact?40:56,row=compact?48:70;
    _heading.frame=CGRectMake(pad,0,width-80,top);_dismissButton.frame=CGRectMake(w-pad-76,0,76,top);
    CGFloat tab=(width-2*gap)/3;
    for(ELStageTile *b in _slots)b.frame=CGRectMake(pad+b.tag*(tab+gap),top,tab,row);
    CGFloat y=top+row+gap;
    _mode.frame=CGRectMake(pad,y,MIN(width-115,374),34);
    _resetButton.frame=CGRectMake(w-pad-110,y-3,110,40);
    y+=36;_statusText.frame=CGRectMake(pad,y,width,compact?24:34);y+=compact?25:36;
    _grid.frame=CGRectMake(pad,y,width,MAX(0,h-y-pad));
    int columns=MAX(2,MIN(4,int((width+gap)/(compact?155:222))));
    CGFloat cell=floor((width-(columns-1)*gap)/columns),height=ceil(cell*9/16)+42;
    NSUInteger i=0;
    for(ELStageTile *tile in _choices){
        tile.frame=CGRectMake((i%columns)*(cell+gap),(i/columns)*(height+gap),cell,height);++i;
    }
    _grid.contentSize=CGSizeMake(width,ceil(double(i)/columns)*(height+gap));
}
- (int)index {return elichika::stageSlots::slot([_state[@"current"] intValue]);}
- (void)message:(NSString *)text { _statusText.text=text;_statusText.textColor=[UIColor colorWithRed:.65 green:.13 blue:.19 alpha:1]; }
- (void)retry { [self message:slotText(@"Formation changed. Reopen the picker.",@"편성이 바뀌었어요. 창을 닫고 다시 열어 주세요.",@"編成を確認して開き直してください。",@"請確認編隊後再開啟。")]; }
- (void)request:(int)stage {
    BOOL write=stage>0;
#if defined(SIFAS_STANDALONE)
    NSString *base=[[NSUserDefaults.standardUserDefaults stringForKey:@"ServerEndpoint"] stringByTrimmingCharactersInSet:NSCharacterSet.whitespaceAndNewlineCharacterSet];
#if defined(ELICHIKA_UNIFIED_MV_EXPORT) || !defined(SIFAS_MV_JP)
    if(!base.length)base=@"http://127.0.0.1:8080";
#endif
    NSURLComponents *parts=[NSURLComponents componentsWithString:base?:@""];
    if(![parts.scheme.lowercaseString isEqual:@"http"] || ![@[@"127.0.0.1",@"localhost",@"::1"] containsObject:parts.host.lowercaseString] ||
        !parts.port || parts.user || parts.password || parts.query || parts.fragment || parts.path.length>1){
        [self message:slotText(@"Saving needs a local server.",@"같은 기기의 서버에만 저장할 수 있어요.",@"同じ端末のサーバーで保存してください。",@"只能儲存到本機伺服器。")];return;
    }
#ifdef SIFAS_MV_JP
    parts.path=@"/sifac/runtime/jp/formation";
#else
    parts.path=@"/sifac/runtime/formation";
#endif
#endif
    const int idx=[self index];
    if(idx<0 || (write && _server.count!=3)){[self retry];return;}
    NSDictionary *input=write?@{@"live":_state[@"live"],@"slot":_state[@"current"],@"stage":@(stage),@"expected":_server[idx]}:@{@"live":_state[@"live"]};
#if defined(SIFAS_STANDALONE)
    NSMutableURLRequest *q=[NSMutableURLRequest requestWithURL:parts.URL cachePolicy:NSURLRequestReloadIgnoringLocalCacheData timeoutInterval:5];
    q.HTTPMethod=@"POST";q.HTTPBody=[NSJSONSerialization dataWithJSONObject:input options:0 error:nil];
    [q setValue:@"application/json" forHTTPHeaderField:@"Content-Type"];[q setValue:@"1" forHTTPHeaderField:@"X-Elichika-Formation"];
#endif
    NSInteger serial=++_generation;_saving=write;
    _dismissButton.enabled=!write;_card.userInteractionEnabled=!write;
    _statusText.text=write?slotText(@"Saving…",@"저장 중…",@"保存中…",@"儲存中…"):slotText(@"Checking server…",@"서버 확인 중…",@"確認中…",@"檢查中…");
    __weak ELStageChooser *weak=self;
    void (^finish)(NSInteger,id)=^(NSInteger status,id result){
        dispatch_async(dispatch_get_main_queue(),^{
            ELStageChooser *panel=weak;if(!panel.window||panel.generation!=serial)return;
            panel.saving=NO;panel.dismissButton.enabled=YES;panel.card.userInteractionEnabled=YES;
            NSArray *values=[result isKindOfClass:NSDictionary.class]?result[@"stages"]:nil;
            BOOL valid=[values isKindOfClass:NSArray.class]&&values.count==3&&[result[@"live"] isEqual:input[@"live"]];
            if(valid)for(id n in values)if(![n isKindOfClass:NSNumber.class]||[n intValue]<1||[n intValue]>112)valid=NO;
            if(status==409&&valid){
                panel.server=values;[panel refresh];
                [panel message:slotText(@"Server changed. Select again.",@"서버 배정이 바뀌었어요. 다시 골라 주세요.",@"サーバーが変更されました。選び直してください。",@"伺服器已變更。請重新選擇。")];return;
            }
            if(status!=200||!valid||(write&&[values[idx] intValue]!=stage)){
                panel.server=nil;
                NSDictionary *details=[result isKindOfClass:NSDictionary.class]?result:nil;
                NSString *reason=details[@"error"];
                NSString *hint=slotText(@"Could not read stage data.",@"무대 정보를 읽지 못했어요.",@"ステージ情報を取得できません。",@"無法讀取舞台資訊。");
                if([reason isEqual:@"not_ready"])hint=slotText(@"Wait for the built-in server.",@"내장 서버가 준비된 뒤 다시 열어 주세요.",@"内蔵サーバーの準備をお待ちください。",@"請等候內建伺服器就緒。");
                if([reason isEqual:@"busy"])hint=slotText(@"Server busy. Try again.",@"내장 서버가 작업 중이에요. 잠시 후 다시 시도해 주세요.",@"処理中です。再試行してください。",@"伺服器忙碌中，請重試。");
                if([reason isEqual:@"assignment"])hint=slotText(@"Check the installed song and stages.",@"설치된 SIFAC 곡과 무대 배정을 확인해 주세요.",@"曲とステージの割当を確認してください。",@"請檢查已安裝的歌曲與舞台。");
                if([reason isEqual:@"database"])hint=slotText(@"Stage database error.",@"무대 DB에 접근하지 못했어요.",@"ステージDBエラーです。",@"舞台資料庫錯誤。");
                NSString *code=details[@"sqlite"]?[NSString stringWithFormat:@"SQLite %@",details[@"sqlite"]]:reason?:[NSString stringWithFormat:@"response %ld",(long)status];
                [panel message:[NSString stringWithFormat:@"%@  ·  MV %@ / %@",hint,input[@"live"],code]];return;
            }
            panel.server=values;
            if(!write){[panel refresh];return;}
            if(panel.busy()||!SIFASMVBindingsStageChoices(panel.state,stage,YES)){[panel retry];return;}
            [panel close];
        });
    };
#if defined(SIFAS_STANDALONE)
    NSURLSessionConfiguration *config=NSURLSessionConfiguration.ephemeralSessionConfiguration;
    config.timeoutIntervalForResource=6;config.HTTPShouldSetCookies=NO;config.connectionProxyDictionary=@{};
    NSURLSession *session=[NSURLSession sessionWithConfiguration:config delegate:self delegateQueue:nil];
    [[session dataTaskWithRequest:q completionHandler:^(NSData *data,NSURLResponse *response,__unused NSError *error){
        NSInteger status=[(NSHTTPURLResponse*)response statusCode];
        id result=data.length && data.length<=512?[NSJSONSerialization JSONObjectWithData:data options:0 error:nil]:nil;
        finish(status,result);
    }] resume];
    [session finishTasksAndInvalidate];
#else
#ifdef SIFAS_MV_JP
    const int japanese=1;
#else
    const int japanese=0;
#endif
    dispatch_async(dispatch_get_global_queue(QOS_CLASS_USER_INITIATED,0),^{
        @autoreleasepool {
            char *reply=ElichikaServerFormation(japanese,[input[@"live"] intValue],[input[@"slot"] intValue],
                                                   stage,[input[@"expected"] intValue]);
            NSData *bytes=reply?[NSData dataWithBytes:reply length:strlen(reply)]:nil;
            if(reply)ElichikaServerFree(reply);
            id obj=bytes?[NSJSONSerialization JSONObjectWithData:bytes options:0 error:nil]:nil;
            NSDictionary *response=[obj isKindOfClass:NSDictionary.class]?obj:nil;
            finish([response[@"conflict"] boolValue]?409:(response[@"error"]?503:200),response);
        }
    });
#endif
}
- (void)URLSession:(NSURLSession *)session task:(NSURLSessionTask *)task willPerformHTTPRedirection:(NSHTTPURLResponse *)response newRequest:(NSURLRequest *)request completionHandler:(void (^)(NSURLRequest *))completionHandler {
    (void)session;(void)task;(void)response;(void)request;completionHandler(nil);
}
- (void)open:(NSDictionary *)state {
    _state=state;_server=nil;
    _heading.text=slotText(@"SIFAC  ·  Change stage",@"SIFAC  ·  무대 바꾸기",@"SIFAC  ·  ステージ変更",@"SIFAC  ·  更換舞台");
    [self refresh];[self request:0];
}
- (void)selectSlot:(UIButton *)button {
    if(_saving||_busy()||button.tag==[self index])return;
    NSDictionary *next=SIFASMVBindingsStagePicker(_state,elichika::stageSlots::ids[button.tag]);
    if(!next){[self retry];return;}
    [self open:next];
}
- (void)selectPhoto:(UIButton *)sender {
    if(_saving||_busy())return;
    if(![_state isEqualToDictionary:SIFASMVBindingsStagePicker(nil,0)]){[self retry];return;}
    if(_mode.selectedSegmentIndex==0){
        if(_server.count!=3){[self request:0];return;}
        [self request:(int)sender.tag];return;
    }
    if(SIFASMVBindingsStageChoices(_state,(int)sender.tag,NO))[self close];else [self retry];
}
- (void)resetSlot {
    if(_saving||_busy())return;
    if(_mode.selectedSegmentIndex==1){
        if(SIFASMVBindingsStageChoices(_state,0,NO))[self close];else [self retry];return;
    }
    int i=[self index];if(i<0||![_state isEqualToDictionary:SIFASMVBindingsStagePicker(nil,0)]){[self retry];return;}
    int original=[_state[@"models"][i] intValue];
    if(original>0 && _server.count==3)[self request:original];else [self request:0];
}
- (void)refresh {
    if(_saving)return;
    BOOL persist=_mode.selectedSegmentIndex==0;
    int index=[self index];
    if(index<0 || _busy()){[self retry];return;}
    _options=SIFASMVBindingsStageChoices(_state,-1,persist);
    if(!_options){[self retry];return;}
    for(UIView *v in _slots)[v removeFromSuperview];[_slots removeAllObjects];
    for(UIView *v in _choices)[v removeFromSuperview];[_choices removeAllObjects];
    NSArray *titles=@[slotText(@"Auditorium",@"강당",@"講堂",@"禮堂"),slotText(@"Outdoors",@"야외",@"屋外",@"戶外"),slotText(@"Special",@"특별",@"特別",@"特別")];
    int next=[_options[@"next"] intValue],visible=0;
    for(int i=0;i<3;i++){
        BOOL selected=i==index;
        int model=[_state[@"models"][i] intValue],saved=[_state[@"savedModels"][i] intValue];
        int n=(selected&&next)?next:(saved?saved:model);
        if(selected)visible=n;
        ELStageTile *b=[ELStageTile new];b.tag=i;b.slotTile=YES;b.badge.hidden=YES;
        b.photo.image=stagePhoto(n);b.caption.text=[NSString stringWithFormat:@"%@%@\n%@",selected?@"✓ ":@"",titles[i],syncedStageName(n)];
        b.accessibilityLabel=b.caption.text;b.accessibilityTraits=UIAccessibilityTraitButton|(selected?UIAccessibilityTraitSelected:0);
        b.layer.borderWidth=selected?3:1;b.layer.borderColor=(selected?stageGold():UIColor.lightGrayColor).CGColor;
        if(!([_state[@"available"] intValue]&(1<<i))){b.enabled=NO;b.alpha=.38;}
        [b addTarget:self action:@selector(selectSlot:) forControlEvents:UIControlEventTouchUpInside];
        [_card addSubview:b];[_slots addObject:b];
    }
    int remote=_server.count==3?_server[index].intValue:0;
    _statusText.textColor=stageInk();
    _statusText.text=persist?[NSString stringWithFormat:@"%@  ·  %@%@",
        titles[index],slotText(@"Tap a photo to save this slot only.",@"사진을 누르면 이 칸만 저장돼요.",@"写真を押すとこの枠だけ保存します。",@"點選照片只儲存此欄位。"),
        remote?[NSString stringWithFormat:@"    %@  %@",slotText(@"Server",@"서버",@"サーバー",@"伺服器"),syncedStageName(remote)]:@""]
        :slotText(@"Same deck and slot, within 2 minutes. No server change.",@"2분 안에 같은 칸과 편성으로 재생해 주세요. 서버에는 저장하지 않아요.",@"同じ枠と編成で2分以内に再生してください。",@"限兩分鐘內以相同編隊及欄位播放。");
    _resetButton.enabled=persist?remote>0:next>0;
    for(NSNumber *value in _options[@"stages"]){
        int n=value.intValue;
        ELStageTile *b=[ELStageTile new];b.tag=n;b.photo.image=stagePhoto(n);
        NSString *detail=stageWarning([_state[@"live"] intValue],n);
        b.caption.text=[syncedStageName(n) stringByAppendingString:detail];
        BOOL chosen=n==visible;
        b.layer.borderWidth=chosen?3:1;b.layer.borderColor=(chosen?stageGold():[UIColor colorWithWhite:.82 alpha:1]).CGColor;
        b.badge.text=chosen?slotText(@"✓ Selected",@"✓ 선택 중",@"✓ 選択中",@"✓ 已選"):n==remote?slotText(@"Server",@"서버",@"サーバー",@"伺服器"):[NSString stringWithFormat:@"st%03d",n];
        b.accessibilityLabel=[NSString stringWithFormat:@"%@ %@",b.caption.text,b.badge.text];
        [b addTarget:self action:@selector(selectPhoto:) forControlEvents:UIControlEventTouchUpInside];
        [_grid addSubview:b];[_choices addObject:b];
    }
    if(!_choices.count)[self message:slotText(@"Download the stages first.",@"선택할 수 있는 무대를 먼저 다운로드해 주세요.",@"先にステージを取得してください。",@"請先下載舞台。")];
    _grid.contentOffset=CGPointZero;[self setNeedsLayout];
}
@end

@interface SIFASMVDeviceCheck : NSObject {
    // The machine and its world belong to main. The report is shared with the
    // sampler, which goes on when a long frame holds main.
    Machine _machine;
    World _world;
    std::mutex _lock;
    Report _report;
    std::vector<std::string> _names;
    elichika::MVScreenAwake _screen;
    BOOL _running, _writing; // _writing: a report is being made from the folder.
    NSTimer *_timer;
    dispatch_queue_t _files, _worker;
    dispatch_source_t _sampler;
    int _log;
    // The loaded MV and the two that the check opens again.
    int _identity;
    NSDictionary *_selection, *_first, *_stock;
    uint64_t _opening;
    NSURL *_movie;
    NSMutableDictionary<NSString *,NSArray<NSNumber *> *> *_parts;
    double _leftAt;
    SIFASMVCheckPanel *_panel;
    Say _prompt;
    NSTimer *_noticeTimer;
}
+ (instancetype)shared;
- (void)present;
- (void)start;
- (void)showProgress;
- (void)showResult:(NSString *)text file:(NSURL *)file;
- (void)lookForUnfinished;
@end

@implementation SIFASMVDeviceCheck
+ (instancetype)shared {
    static SIFASMVDeviceCheck *value; static dispatch_once_t once;
    dispatch_once(&once, ^{ value=[SIFASMVDeviceCheck new]; }); return value;
}
- (instancetype)init {
    if ((self=[super init])) {
        _files=dispatch_queue_create("app.elichika.device-check",dispatch_queue_attr_make_with_qos_class(DISPATCH_QUEUE_SERIAL,QOS_CLASS_USER_INITIATED,0));
        _worker=dispatch_queue_create("app.elichika.device-check-work",dispatch_queue_attr_make_with_qos_class(DISPATCH_QUEUE_SERIAL,QOS_CLASS_UTILITY,0));
        _log=-1;
    }
    return self;
}
- (void)fact:(const char *)name value:(NSString *)value {
    const std::lock_guard<std::mutex> hold(_lock);
    _report.fact(name,ELMVBytes(value));
}
- (void)save {
    dispatch_async(_files, ^{
        std::string text;
        {
            const std::lock_guard<std::mutex> hold(_lock);
            if (_report.ended>0) return;
            _report.saved=NSDate.date.timeIntervalSince1970;
            text=state(_report);
        }
        ELMVSaveCheck(text);
    });
}
// YES when the state should be written now.
- (BOOL)sampleMemory {
    const ELMVMemory memory=ELMVMemoryNow();
    const std::lock_guard<std::mutex> hold(_lock);
    _report.memory(NSDate.date.timeIntervalSince1970,memory.used,memory.left,memory.most);
    return _report.due();
}

#pragma mark Running

- (void)start {
    NSAssert(NSThread.isMainThread,@"The device check belongs to main");
    if (_running || _writing) return;
    // The form may have been open for long: an export of the player's own can run by now.
    if (NSString *refusal=[self refusal]) { [self showForm:refusal start:NO file:ELMVLastCheckReport() shareTitle:Say::ShareLast]; return; }
    NSFileManager *files=NSFileManager.defaultManager;
    [files removeItemAtURL:ELMVCheckFolder() error:NULL];
    [files createDirectoryAtURL:ELMVCheckFolder() withIntermediateDirectories:YES attributes:nil error:NULL];
    ELMVReserveSpace();
    _running=YES;
    _machine={}; _world={};
    _world.mac=SIFASMVStandaloneRunOnMac();
    _identity=0; _selection=_first=_stock=nil; _movie=nil; _parts=[NSMutableDictionary new];
    _names=ELMVPrivateNames();
    NSString *check=nil, *detail=nil;
    SIFASMVBindingsQueueSelectionChecked(&check,&detail,NULL);
    NSDictionary *bindings=SIFASMVBindingsStatus();
    _world.accepted=[bindings[@"installed"] boolValue] && ![check isEqual:@"runtime.rejected"];
    _world.detail=_world.accepted ? "" : ELMVBytes([NSString stringWithFormat:@"%@: %@",check ?: @"",detail ?: @""]);
    NSString *fovDetail=nil, *fov=SIFASMVExportFOVFailure(&fovDetail);
    NSDictionary *runtime=SIFASMVBindingsSifacRuntime();
    {
        const std::lock_guard<std::mutex> hold(_lock);
        _report={};
        _report.started=NSDate.date.timeIntervalSince1970;
        _report.offset=int(NSTimeZone.localTimeZone.secondsFromGMT);
        _report.mac=_world.mac;
        ELMVDeviceFacts(_report);
        for (NSString *key in @[@"profile",@"installed",@"quarantined",@"phase",@"lastFailure"])
            _report.fact("bindings."+ELMVBytes(key),ELMVBytes([bindings[key] description]));
        _report.fact("bindings.fov",ELMVBytes(fov ? [NSString stringWithFormat:@"%@: %@",fov,fovDetail ?: @""] : @"ok"));
        _report.fact("sifac.tables",ELMVBytes(runtime[@"tables"]));
        _report.fact("sifac.runtime_set",ELMVBytes(runtime[@"set"] ?: @"none"));
        _report.fact("sifac.runtime_origin",ELMVBytes(runtime[@"origin"]));
#if defined(SIFAS_STANDALONE)
        char last[256]; SIFACRuntimeSyncLast(last,sizeof(last));
        _report.fact("sifac.last_sync",*last ? last : "none in this run");
#else
        _report.fact("sifac.last_sync","this app's own server writes the files");
#endif
    }
    _log=open(ELMVCheckFile(ELMVCheckLog).fileSystemRepresentation,O_WRONLY|O_CREAT|O_TRUNC|O_APPEND,0600);
    elichika::logKeeper().copyTo(_log);
    NSLog(@"SIFAS device check: started");
    dispatch_async(_worker, ^{
        const std::string index=ELMVRuntimeIndex(runtime[@"folder"]), space=ELMVFreeSpace();
        dispatch_async(dispatch_get_main_queue(), ^{
            if (!_running) return;
            [self fact:"sifac.runtime_index" value:@(index.c_str())];
            [self fact:"device.free_mb" value:@(space.c_str())];
            _world.informed=true;
        });
    });
    SIFASMVExportReserveForCheck(YES);
    UIApplication *app=UIApplication.sharedApplication;
    if (!_world.mac) { _screen.hold(app.idleTimerDisabled); app.idleTimerDisabled=YES; }
    NSNotificationCenter *center=NSNotificationCenter.defaultCenter;
    [center addObserver:self selector:@selector(memoryWarning) name:UIApplicationDidReceiveMemoryWarningNotification object:nil];
    [center addObserver:self selector:@selector(appLeft) name:UIApplicationDidEnterBackgroundNotification object:nil];
    [center addObserver:self selector:@selector(appReturned) name:UIApplicationDidBecomeActiveNotification object:nil];
    // About once a second, also while main is busy.
    _sampler=dispatch_source_create(DISPATCH_SOURCE_TYPE_TIMER,0,0,_files);
    dispatch_source_set_timer(_sampler,DISPATCH_TIME_NOW,NSEC_PER_SEC,NSEC_PER_SEC/10);
    dispatch_source_set_event_handler(_sampler, ^{ if ([self sampleMemory]) [self save]; });
    dispatch_resume(_sampler);
    __weak SIFASMVDeviceCheck *weakSelf=self;
    _timer=[NSTimer timerWithTimeInterval:.5 repeats:YES block:^(__unused NSTimer *timer) { [weakSelf tick]; }];
    [NSRunLoop.mainRunLoop addTimer:_timer forMode:NSRunLoopCommonModes];
    _prompt=Say::None;
    [self showProgress];
}
- (void)cancel { _machine.cancel(); }
- (void)memoryWarning {
    [self sampleMemory];
    {
        const std::lock_guard<std::mutex> hold(_lock);
        if (_report.step<StepCount) _report.steps[_report.step].warnings++;
    }
    NSLog(@"SIFAS device check: iOS reported low memory");
    [self save];
}
- (void)appLeft {
    NSDictionary *status=SIFASMVExportStatus();
    _world.absences++;
    if (_world.rendering) {
        _world.departures++;
        _leftAt=NSProcessInfo.processInfo.systemUptime;
        [self fact:"switch.frame_when_leaving" value:[status[@"videoFrames"] description]];
    }
    NSLog(@"SIFAS device check: the app left the screen at frame %@",status[@"videoFrames"] ?: @0);
    [self save];
}
- (void)appReturned {
    if (!(_leftAt>0)) return;
    [self fact:"switch.seconds_away" value:[NSString stringWithFormat:@"%.1f",NSProcessInfo.processInfo.systemUptime-_leftAt]];
    [self fact:"switch.frame_when_back" value:[SIFASMVExportStatus()[@"videoFrames"] description]];
    _leftAt=0;
    NSLog(@"SIFAS device check: the app is back");
}
// Everything comes from bindings that the MP4 queue uses too.
- (void)readScene {
    Scene &scene=_world.scene;
    NSDictionary *song=SIFASMVBindingsSongSnapshot();
    const int identity=[song[@"scene_identity"] intValue];
    // An export owns the MV; the same one is there again when it has ended.
    if (identity && identity!=_identity) { _identity=identity; _selection=nil; scene.load++; }
    NSString *check=nil, *detail=nil;
    if (identity && !_selection) _selection=SIFASMVBindingsQueueSelectionChecked(&check,&detail,NULL);
    scene.loaded=identity && _selection;
    scene.position=[song[@"current_time_ms"] intValue]; scene.length=[song[@"music_length_ms"] intValue];
    NSDictionary *sifac=SIFASMVBindingsSifacStatus();
    NSDictionary<NSString *,NSArray<NSNumber *> *> *parts=sifac[@"parts"];
    scene.sifacSong=[sifac[@"song"] boolValue]; scene.sifacStage=[sifac[@"stage"] boolValue];
    scene.known=sifac.count>0; // an empty answer says nothing about the MV
    scene.sifacBound=[sifac[@"bound"] boolValue]; scene.sifacActive=scene.sifacBound || parts.count;
    if (scene.known) _world.renderer=[sifac[@"tables"] boolValue];
    NSString *problem=sifac[@"problem"];
    // An export owns the MV: then only the SIFAC side can say something.
    if (!scene.loaded && !_world.rendering) problem=check ? [NSString stringWithFormat:@"%@: %@",check,detail ?: @""] : @"no MV";
    else if (!scene.known) problem=@"no answer about the SIFAC state";
    else if (!problem.length) problem=[[parts.allKeys sortedArrayUsingSelector:@selector(compare:)] componentsJoinedByString:@", "];
    scene.detail=ELMVBytes(problem);
    for (NSString *name in parts) {
        NSArray<NSNumber *> *now=parts[name], *most=_parts[name];
        _parts[name]=@[@(MAX(now[0].integerValue,most[0].integerValue)),@(MAX(now[1].integerValue,most[1].integerValue))];
    }
}
// How much of every SIFAC part was shown at once: "lights 12/18".
- (void)keepParts:(const char *)step {
    NSDictionary *gaze=SIFASMVBindingsHandGaze(std::string(step)=="mp4");
    if (gaze.count&&[gaze[@"live"] isEqual:_selection[@"live_master_id"]]) {
        [self fact:(std::string(step)+".hand_gaze.timeline_requests").c_str() value:[gaze[@"requests"] stringValue]];
        [self fact:(std::string(step)+".hand_gaze.song_total").c_str() value:[gaze[@"songTotal"] stringValue]];
        [self fact:(std::string(step)+".hand_gaze.mixer_submissions").c_str() value:[gaze[@"sent"] stringValue]];
        [self fact:(std::string(step)+".hand_gaze.restore_failures").c_str() value:[gaze[@"restoreFailures"] stringValue]];
    }
    for (NSString *name in _parts)
        [self fact:(std::string(step)+".sifac "+ELMVBytes(name)).c_str() value:[NSString stringWithFormat:@"%@/%@",_parts[name][0],_parts[name][1]]];
    [_parts removeAllObjects];
}
- (void)keepSelection:(const char *)name {
    NSDictionary *graphics=_selection[@"graphics"], *sifac=SIFASMVBindingsSifacStatus();
    const auto keep=[&](const char *key, id value) { [self fact:(std::string(name)+"."+key).c_str() value:[value description] ?: @""]; };
    keep("song",_selection[@"live_master_id"]); keep("stage",_selection[@"stage_id"]); keep("deck",_selection[@"deck_type"]);
    keep("difficulty",_selection[@"difficulty_id"]); keep("members",@([_selection[@"members"] count]));
    keep("quality",graphics[@"quality"]); keep("resolution",graphics[@"resolution"]);
    keep("cue",SIFASMVBindingsSongSnapshot()[@"cue"]); keep("length_ms",@(_world.scene.length));
    keep("stage_model",sifac[@"model"]);
}
- (void)tick {
    if (!_running) return;
    UIApplication *app=UIApplication.sharedApplication;
    World &world=_world;
    world.now=NSProcessInfo.processInfo.systemUptime;
    world.date=NSDate.date.timeIntervalSince1970;
    world.working=world.mac || app.applicationState==UIApplicationStateActive;
    world.frames=SIFASMVBindingsMeasuredFrames();
    world.quarantined=[SIFASMVBindingsStatus()[@"quarantined"] boolValue];
    world.rendering=world.exporting==Job::Running && [SIFASMVExportStatus()[@"phase"] isEqual:@"rendering"];
    [self readScene];
    Order order; std::string changes; bool loaded=false;
    const ELMVMemory memory=ELMVMemoryNow();
    {
        const std::lock_guard<std::mutex> hold(_lock);
        Result before[StepCount];
        for (unsigned i=0;i<StepCount;i++) before[i]=_report.steps[i].result;
        order=_machine.tick(world,_report.steps);
        // What was used until now belongs to the step that has ended.
        if (_machine.step()!=_report.step) _report.memory(world.date,memory.used,memory.left,memory.most);
        _report.step=_machine.step();
        for (unsigned i=0;i<StepCount;i++) {
            const StepRecord &step=_report.steps[i];
            if (step.result==before[i]) continue;
            changes+=std::string(" ")+stepNames[i]+"="+resultNames[unsigned(step.result)];
            if (step.reason!=Say::None) changes+=std::string("(")+name(step.reason)+")";
            loaded|=i==LoadedMV && step.result!=Result::Running;
        }
    }
    if (loaded) {
        [self fact:"sifac.bound" value:world.scene.sifacBound ? @"yes" : @"no"];
        [self fact:"sifac.says" value:SIFASMVBindingsSifacStatus()[@"problem"] ?: @""];
    }
    if (!changes.empty()) {
        NSLog(@"SIFAS device check:%s",changes.c_str());
        [self save];
    }
    if (_screen.check(app.idleTimerDisabled)) app.idleTimerDisabled=YES;
    [self carryOut:order];
    if (_running) [self showProgress];
}
- (void)carryOut:(Order)order {
    switch (order) {
    case Order::None: break;
    case Order::KeepFirst: _first=_selection; [self keepSelection:"mv"]; break;
    case Order::KeepStock: _stock=_selection; [self keepSelection:"stock"]; [_parts removeAllObjects]; break;
    case Order::OpenFirst: [self open:_first]; break;
    case Order::OpenStock: [self open:_stock]; break;
    case Order::Measure: SIFASMVBindingsMeasureFrames(YES); [_parts removeAllObjects]; break;
    case Order::Measured: {
        NSDictionary<NSString *,NSNumber *> *frames=SIFASMVBindingsMeasureFrames(NO);
        [self fact:"playback.frames" value:frames[@"frames"].description];
        [self fact:"playback.seconds" value:[NSString stringWithFormat:@"%.1f",frames[@"seconds"].doubleValue]];
        [self fact:"playback.fps" value:[NSString stringWithFormat:@"%.1f",frames[@"rate"].doubleValue]];
        [self fact:"playback.longest_ms" value:[NSString stringWithFormat:@"%.0f",frames[@"longest_ms"].doubleValue]];
        [self fact:"playback.frames_over_50_ms" value:frames[@"over_50_ms"].description];
        [self fact:"playback.pictures" value:@"none; a picture of the running Metal view is not reliable, see the stills of the MP4"];
        [self keepParts:"playback"];
        break;
    }
    case Order::Export: [self export]; break;
    case Order::Stop: SIFASMVCancelExport(); break;
    case Order::Pictures: [self takePictures]; break;
    case Order::Round: {
        [self sampleMemory];
        const std::lock_guard<std::mutex> hold(_lock);
        _report.rounds.push_back({_machine.endedRound(),_machine.endedWithStock(),_report.last.used});
        break;
    }
    case Order::Finish: [self finish]; break;
    }
}
- (void)open:(NSDictionary *)selection {
    const uint64_t opening=++_opening;
    _world.opening=Job::Running; _world.detail.clear();
    const auto fail=[self](NSString *reason) { _world.opening=Job::Failed; _world.detail=ELMVBytes(reason); };
    if (!selection || !SIFASMVBindingsQueueOpen(selection, ^(NSString *error) {
        dispatch_async(dispatch_get_main_queue(), ^{
            if (!_running || opening!=_opening) return;
            // As in the MP4 queue: only the scene load itself confirms the MV.
            if (error.length) fail(error);
            else if (![SIFASMVBindingsQueueSelection() isEqualToDictionary:selection]) fail(@"the game loaded another MV");
            else _world.opening=Job::Done;
        });
    })) fail(@"the game refused to open the MV");
}
- (void)export {
    _world.exporting=Job::Running; _world.closedAway=false; _world.detail.clear(); _world.mp4Problem.clear();
    [_parts removeAllObjects];
    NSString *folder=[@"Device-check-" stringByAppendingString:ELMVTimeName(NSDate.date)];
    const double started=NSProcessInfo.processInfo.systemUptime;
    SIFASMVExportForCheck(exportSeconds,folder, ^(NSDictionary *status, NSURL *output) {
        if (!_running) return;
        _movie=output;
        _world.exporting=output ? Job::Done : Job::Failed;
        _world.closedAway=[status[@"closedAway"] boolValue];
        _world.restored=!status[@"restored"] || [status[@"restored"] boolValue];
        _world.detail=ELMVBytes(status[@"message"]);
        if (!output || !_world.restored) [self fact:"mp4.message" value:status[@"message"]];
        [self fact:"mp4.seconds" value:[NSString stringWithFormat:@"%.1f",NSProcessInfo.processInfo.systemUptime-started]];
        [self fact:"mp4.frames" value:[NSString stringWithFormat:@"%@/%@",status[@"videoFrames"] ?: @0,status[@"frameCount"] ?: @0]];
        [self fact:"mp4.video" value:[NSString stringWithFormat:@"%@x%@ %@ fps %@",status[@"width"] ?: @0,status[@"height"] ?: @0,status[@"fps"] ?: @0,status[@"codec"] ?: @""]];
        [self fact:"mp4.scene_restored" value:_world.restored ? @"yes" : @"no"];
        if (_world.closedAway) [self fact:"switch.closed_by_time_limit" value:@"yes"];
        if (output) {
            NSDictionary *sifac=SIFASMVBindingsSifacStatus();
            _world.mp4Problem=sifac.count ? ELMVBytes(sifac[@"mp4"]) : "no answer about the SIFAC state";
            [self fact:"mp4.sifac_missing" value:_world.mp4Problem.empty() ? @"nothing" : @(_world.mp4Problem.c_str())];
            [self fact:"mp4.place" value:[NSString stringWithFormat:@"exports/%@/%@",folder,output.lastPathComponent]];
            NSNumber *size=[NSFileManager.defaultManager attributesOfItemAtPath:output.path error:NULL][NSFileSize];
            [self fact:"mp4.bytes" value:size.description];
        }
        [self keepParts:"mp4"];
    });
}
- (void)takePictures {
    _world.pictures=Job::Running; _world.detail.clear();
    NSURL *movie=_movie;
    dispatch_async(_worker, ^{
        const ELMVStills stills=ELMVCheckPictures(movie);
        dispatch_async(dispatch_get_main_queue(), ^{
            if (!_running) return;
            _world.pictured=stills.says; _world.detail=ELMVBytes(stills.failure);
            _world.pictures=stills.names ? Job::Done : Job::Failed;
            [self fact:"mp4.file_seconds" value:[NSString stringWithFormat:@"%.2f",stills.seconds]];
            [self fact:"mp4.pictures_at" value:stills.times ?: @""];
            const std::lock_guard<std::mutex> hold(_lock);
            for (NSString *name in stills.names) _report.pictures.push_back(ELMVBytes(name));
        });
    });
}
- (void)finish {
    _running=NO; _writing=YES; ++_opening;
    [_timer invalidate]; _timer=nil;
    dispatch_source_cancel(_sampler); _sampler=nil;
    [NSNotificationCenter.defaultCenter removeObserver:self];
    SIFASMVBindingsMeasureFrames(NO);
    UIApplication *app=UIApplication.sharedApplication;
    app.idleTimerDisabled=_screen.restore(app.idleTimerDisabled);
    SIFASMVExportReserveForCheck(NO);
    NSLog(@"SIFAS device check: finished");
    elichika::logKeeper().copyTo(-1);
    if (_log>=0) close(_log);
    _log=-1;
    [self showProgress];
    const std::vector<std::string> names=_names;
    dispatch_async(_files, ^{
        Report report;
        {
            const std::lock_guard<std::mutex> hold(_lock);
            _report.ended=_report.saved=NSDate.date.timeIntervalSince1970;
            report=_report;
        }
        // If the app ends here, the next start still finds a finished check.
        ELMVSaveFinishedCheck(state(report));
        [self writeReport:report names:names];
    });
}
// Not on main.
- (void)writeReport:(const Report &)report names:(const std::vector<std::string> &)names {
    NSURL *file=ELMVWriteCheckReport(report,ELMVCheckWords,names);
    NSMutableArray<NSString *> *lines=[NSMutableArray new];
    for (const std::string &line:summary(report,ELMVCheckWords)) [lines addObject:@(publicText(line,names).c_str()) ?: @""];
    [lines addObject:file ? @(fill(ELMVCheckWords(Say::ReportPlace),{ELMVBytes(file.lastPathComponent)}).c_str()) : ELMVCheckText(Say::ReportFailed)];
    NSString *text=[lines componentsJoinedByString:@"\n"];
    dispatch_async(dispatch_get_main_queue(), ^{ _writing=NO; [self showResult:text file:file]; });
}

#pragma mark Screen

// The game's own window, or nil while another one is on the screen.
- (UIWindow *)gameWindow {
    UIWindow *window=ElichikaHostPresenter().viewIfLoaded.window;
    return !window || window.hidden || window.windowLevel>=UIWindowLevelAlert ? nil : window;
}
- (SIFASMVCheckPanel *)panel {
    UIWindow *window=[self gameWindow];
    if (!window) return nil;
    if (_panel.window!=window) {
        [_panel removeFromSuperview];
        _panel=[[SIFASMVCheckPanel alloc] initWithFrame:window.bounds];
        _panel.autoresizingMask=UIViewAutoresizingFlexibleWidth|UIViewAutoresizingFlexibleHeight;
        [window addSubview:_panel];
    }
    return _panel;
}
- (void)closePanel { [_panel removeFromSuperview]; _panel=nil; }
- (void)showProgress {
    SIFASMVCheckPanel *panel=[self panel];
    if (!panel) return;
    if (!panel.cardText) {
        __weak SIFASMVDeviceCheck *weakSelf=self;
        [panel showCardWithButton:ELMVCheckText(Say::Cancel) action:^(__unused UIView *source) { [weakSelf cancel]; }];
    }
    // The exporter and the host put their own views on top.
    if (panel.superview.subviews.lastObject!=panel && !panel.window.rootViewController.presentedViewController) [panel.superview bringSubviewToFront:panel];
    const Say prompt=_machine.prompt(_world);
    panel.passesTouches=_machine.needsGame();
    if (prompt!=_prompt && (prompt==Say::AskSwitch || prompt==Say::AskStock || prompt==Say::AskStockStage) && !_world.mac) AudioServicesPlaySystemSound(kSystemSoundID_Vibrate);
    _prompt=prompt;
    const Step step=_machine.step();
    NSString *progress=[NSString stringWithFormat:@"%u/%u · %@",step+1,unsigned(StepCount),ELMVCheckText(stepTitles[step])];
    if (_world.rendering) {
        NSDictionary *status=SIFASMVExportStatus();
        const double total=[status[@"frameCount"] doubleValue];
        if (total>0) progress=[progress stringByAppendingFormat:@" · %.0f%%",100*[status[@"videoFrames"] doubleValue]/total];
    }
    panel.cardText.text=[NSString stringWithFormat:@"%@\n%@",progress,ELMVCheckText(prompt)];
}
- (void)share:(NSURL *)file from:(UIView *)source {
    if (!ELMVFileExists(file)) return;
    UIActivityViewController *share=[[UIActivityViewController alloc] initWithActivityItems:@[file] applicationActivities:nil];
    share.popoverPresentationController.sourceView=source; share.popoverPresentationController.sourceRect=source.bounds;
    [ElichikaHostPresenter() presentViewController:share animated:YES completion:nil];
}
- (void)showForm:(NSString *)text start:(BOOL)start file:(NSURL *)file shareTitle:(Say)title {
    NSMutableArray<NSString *> *titles=[NSMutableArray new]; NSMutableArray<void (^)(UIView *)> *actions=[NSMutableArray new];
    __weak SIFASMVDeviceCheck *weakSelf=self;
    if (start) { [titles addObject:ELMVCheckText(Say::Start)]; [actions addObject:^(__unused UIView *source) { [weakSelf start]; }]; }
    if (file) { [titles addObject:ELMVCheckText(title)]; [actions addObject:^(UIView *source) { [weakSelf share:file from:source]; }]; }
    [titles addObject:ELMVCheckText(Say::Close)]; [actions addObject:^(__unused UIView *source) { [weakSelf closePanel]; }];
    [[self panel] showForm:ELMVCheckText(Say::Title) text:text buttons:titles actions:actions];
}
// Waits for the game's window: a report of the last run is ready before it.
- (void)showResult:(NSString *)text file:(NSURL *)file {
    [_noticeTimer invalidate]; _noticeTimer=nil;
    if (_running) return;
    UIWindow *window=[self gameWindow];
    if (window && !window.rootViewController.presentedViewController && UIApplication.sharedApplication.applicationState==UIApplicationStateActive) {
        [self showForm:text start:NO file:file shareTitle:Say::Share];
        if (!SIFASMVStandaloneRunOnMac()) AudioServicesPlaySystemSound(kSystemSoundID_Vibrate);
        return;
    }
    __weak SIFASMVDeviceCheck *weakSelf=self;
    _noticeTimer=[NSTimer scheduledTimerWithTimeInterval:2 repeats:NO block:^(__unused NSTimer *timer) { [weakSelf showResult:text file:file]; }];
}
// Why a check cannot start now, or nil.
- (NSString *)refusal {
    if (NSString *obstacle=SIFASMVExportCheckObstacle()) return obstacle;
    NSString *check=nil; BOOL transient=NO;
    Candidate mv; mv.selected=SIFASMVBindingsQueueSelectionChecked(&check,NULL,&transient)!=nil;
    mv.transient=transient; mv.check=ELMVBytes(check);
    NSDictionary *sifac=SIFASMVBindingsSifacStatus();
    mv.known=sifac.count>0; mv.live=[sifac[@"live"] intValue]; mv.song=[sifac[@"song"] boolValue];
    const Say why=elichika::check::refusal(mv);
    return why==Say::None ? nil : ELMVCheckText(why);
}
- (void)present {
    if (!ElichikaHostShowGame()) return;
    if (_running || _writing) { if (_running) [self showProgress]; return; }
    NSString *refusal=[self refusal];
    NSString *intro=[@[ELMVCheckText(Say::IntroWhat),ELMVCheckText(SIFASMVStandaloneRunOnMac() ? Say::IntroMac : Say::IntroSwitch),
                       ELMVCheckText(Say::IntroStock),ELMVCheckText(Say::IntroEnd)] componentsJoinedByString:@"\n\n"];
    [self showForm:refusal ?: intro start:!refusal file:ELMVLastCheckReport() shareTitle:Say::ShareLast];
}
// A check that the end of the app cut off. Nothing is started again.
- (void)lookForUnfinished {
    if (!ELMVFileExists(ELMVCheckFile(ELMVCheckState))) return;
    const std::vector<std::string> names=ELMVPrivateNames();
    _writing=YES;
    dispatch_async(_files, ^{
        Report report;
        if (!readState(ELMVContents(ELMVCheckFile(ELMVCheckState)),report)) { // written by another version
            [NSFileManager.defaultManager removeItemAtURL:ELMVCheckFolder() error:NULL];
            dispatch_async(dispatch_get_main_queue(), ^{ _writing=NO; [self showResult:ELMVCheckText(Say::StoppedUnreadable) file:nil]; });
            return;
        }
        report.close();
        [self writeReport:report names:names];
    });
}
// Stage selection is independent of a device check. Reuse only the window
// layout and localized labels. No scene is opened and no play action is sent.
static NSString *slotText(NSString *en,NSString *ko,NSString *ja,NSString *zh) {
    const NSUInteger language=ELMVLanguageIndex();
    return language<3 ? @[en,ko,ja][language] : ELMVChineseScript(zh);
}
static NSString *stageWarning(int live,int stage) {
    auto hit=elichika::stageSlots::obstruction(live,stage);
    if(!hit.level)return @"";
    NSString *detail=hit.level==2
        ?slotText(@"Stage may hide the performers",@"무대가 멤버를 가릴 수 있어요",
                  @"ステージがメンバーを隠す場合があります",@"舞台可能遮住成員")
        :slotText(@"Camera may intersect the stage",@"카메라가 무대와 겹칠 수 있어요",
                  @"カメラがステージと重なる場合があります",@"鏡頭可能與舞台重疊");
    return [NSString stringWithFormat:@"\n%d:%02d · %@",hit.second/60,hit.second%60,detail];
}
static NSString *syncedStageName(int number) {
    switch(number) {
        case 1: return slotText(@"Stage of Live",@"스테이지 오브 라이브",@"ステージ・オブ・ライブ",@"演唱會舞台");
        case 2: return slotText(@"School Gymnasium",@"학원 체육관",@"学園の体育館",@"學園體育館");
        case 3: return slotText(@"Beach",@"해변",@"ビーチ",@"海灘");
        case 4: return slotText(@"Pedestrian Street",@"보행자 천국",@"歩行者天国",@"行人徒步區");
        case 5: return slotText(@"Outdoor Arena",@"야외 아레나",@"野外アリーナ",@"戶外競技場");
        case 6: return slotText(@"Night and Light",@"나이트 앤 라이트",@"ナイト・アンド・ライト",@"夜晚與燈光");
        case 7: return slotText(@"Grass Park",@"잔디 공원",@"芝生の公園",@"草地公園");
        case 8: return slotText(@"Fairy Tale World",@"메르헨 월드",@"メルヘンワールド",@"童話世界");
        case 9: return slotText(@"Broadway",@"브로드웨이",@"ブロードウェイ",@"百老匯");
        case 11: return slotText(@"Grand Castle",@"그랜드 캐슬",@"グランドキャッスル",@"大城堡");
        case 12: return slotText(@"Chinatown",@"차이나타운",@"チャイナタウン",@"唐人街");
        case 13: return slotText(@"Cyberspace",@"사이버 스페이스",@"サイバースペース",@"網路空間");
        case 14: return slotText(@"Dream Marine",@"드림 마린호",@"ドリームマリン号",@"夢幻海洋號");
        case 15: return slotText(@"Twinkle Park",@"트윙클 파크",@"トゥインクルパーク",@"閃耀公園");
        case 16: return slotText(@"Floral Garden",@"플로럴 가든",@"フローラルガーデン",@"花卉庭園");
        case 17: return slotText(@"Nine's Dream Hall",@"나인즈 드림 홀",@"ナインズドリームホール",@"九人夢想廳");
        case 18: return slotText(@"Seaside Park",@"해변 공원",@"海辺の公園",@"海濱公園");
        case 19: return slotText(@"Cherry Blossom Garden",@"벚꽃 정원 (가칭)",@"桜の庭園（仮）",@"櫻花庭園（暫稱）");
        case 101: return slotText(@"Grand Arena",@"그랜드 아레나",@"グランドアリーナ",@"大競技場");
        case 102: return slotText(@"Sunshine Arena · Day",@"선샤인 아레나 · 낮",@"サンシャインアリーナ・昼",@"陽光競技場（日間）");
        case 103: return slotText(@"Sunshine Arena · Sunset",@"선샤인 아레나 · 노을",@"サンシャインアリーナ・夕",@"陽光競技場（日落）");
        case 104: return slotText(@"Sunshine Arena · Night",@"선샤인 아레나 · 밤",@"サンシャインアリーナ・夜",@"陽光競技場（夜間）");
        case 105: return slotText(@"Natural Cafe",@"내추럴 카페",@"ナチュラルカフェ",@"自然咖啡館");
        case 106: return slotText(@"Twilight City",@"트와일라이트 시티",@"トワイライトシティ",@"暮色之城");
        case 107: return slotText(@"Rock Fire",@"록 파이어",@"ロックファイア",@"搖滾烈火");
        case 108: return slotText(@"Nakamise Street",@"나카미세 상점가",@"仲見世通り",@"仲見世商店街");
        case 109: return slotText(@"Ancient City Garden",@"고도 정원",@"古都の庭園",@"古都庭園");
        case 110: return slotText(@"Tropical Resort",@"트로피컬 리조트",@"トロピカルリゾート",@"熱帶度假村");
        case 111: return slotText(@"Live of Night Rock",@"라이브 오브 나이트 록",@"ライブ・オブ・ナイトロック",@"搖滾之夜");
        case 112: return slotText(@"Starry Hill Road",@"별밤 언덕길 (가칭)",@"星空の坂道（仮）",@"星空坡道（暫稱）");
        default: return @"";
    }
}
+ (UIAlertAction *)playbackOutlineAction {
    NSNumber *preference=SIFASMVBindingsPlaybackOutlines();
    if (!preference) return nil;
    const BOOL enable=!preference.boolValue;
    NSString *title=enable
        ? slotText(@"SIFAC MV · Thin distant outlines",@"SIFAC MV · 먼 인물 외곽선 가늘게",
                   @"SIFAC MV · 遠くの輪郭線を細くする",@"SIFAC MV · 細化遠處人物輪廓")
        : slotText(@"SIFAC MV · Restore normal outlines",@"SIFAC MV · 인물 외곽선 원래대로",
                   @"SIFAC MV · 輪郭線を元に戻す",@"SIFAC MV · 恢復人物輪廓");
    return [UIAlertAction actionWithTitle:title style:UIAlertActionStyleDefault handler:^(__unused UIAlertAction *action) {
        SIFASMVBindingsSetPlaybackOutlines(enable);
    }];
}
+ (UIAlertAction *)playbackFabricAction {
    NSNumber *preference=SIFASMVBindingsPlaybackFabric();
    if (!preference) return nil;
    const BOOL enable=!preference.boolValue;
    NSString *title=enable
        ? slotText(@"MV · Smooth costume patterns",@"MV · 의상 무늬 부드럽게",
                   @"MV · 衣装の模様を滑らかにする",@"MV · 平滑服裝圖樣")
        : slotText(@"MV · Restore costume filtering",@"MV · 의상 무늬 원래대로",
                   @"MV · 衣装の模様を元に戻す",@"MV · 還原服裝圖樣");
    return [UIAlertAction actionWithTitle:title style:UIAlertActionStyleDefault handler:^(__unused UIAlertAction *action) {
        SIFASMVBindingsSetPlaybackFabric(enable);
    }];
}
+ (NSString *)homePreviewTitle {
    return SIFASMVBindingsPreviewActive()
        ? slotText(@"Disconnect costume preview",@"의상 미리보기 연결 끊기",@"衣装のプレビューを切断",@"中斷服裝預覽")
        : slotText(@"Home & MV costumes · Mac",@"홈·MV 의상 미리보기 · Mac",@"ホーム・MV衣装プレビュー · Mac",@"主頁與 MV 服裝預覽 · Mac");
}
+ (void)presentHomePreview {
    if (SIFASMVBindingsPreviewActive()) { SIFASMVBindingsStopPreview(); return; }
    UIViewController *host=ElichikaHostPresenter();
    if (!host || host.presentedViewController) return;
#ifdef SIFAS_MV_JP
    NSString *edition=@"JP";
#else
    NSString *edition=@"GL";
#endif
    NSString *note=slotText(@"On Home or in a 3D MV, paste the two-minute code from the Mac Server menu. Check connection on the Mac. Only the current costume body changes temporarily.",
        @"홈이나 3D MV에서 Mac의 서버 메뉴에서 복사한 코드를 2분 안에 붙여넣으세요. 연결 결과는 Mac에서 확인하세요. 현재 입은 의상의 몸체만 잠시 바뀝니다.",
        @"ホームまたは3D MVでMacのサーバーメニューのコードを2分以内に貼り付けてください。接続はMacで確認できます。着用中の衣装の胴体だけが一時的に変わります。",
        @"請在主頁或 3D MV 於兩分鐘內貼上 Mac 伺服器選單的代碼，並在 Mac 確認連線。只會暫時更換目前服裝的身體部分。");
    UIAlertController *box=[UIAlertController alertControllerWithTitle:[[self homePreviewTitle] stringByAppendingFormat:@" · %@",edition]
        message:note preferredStyle:UIAlertControllerStyleAlert];
    [box addTextFieldWithConfigurationHandler:^(UITextField *input) {
        input.secureTextEntry=YES;
        input.autocapitalizationType=UITextAutocapitalizationTypeNone;
        input.autocorrectionType=UITextAutocorrectionTypeNo;
        input.spellCheckingType=UITextSpellCheckingTypeNo;
        input.placeholder=[edition stringByAppendingString:@"-…"];
    }];
    __weak UITextField *field=box.textFields.firstObject;
    [box addAction:[UIAlertAction actionWithTitle:slotText(@"Cancel",@"취소",@"キャンセル",@"取消")
        style:UIAlertActionStyleCancel handler:nil]];
    [box addAction:[UIAlertAction actionWithTitle:slotText(@"Connect",@"연결",@"接続",@"連線")
        style:UIAlertActionStyleDefault handler:^(__unused UIAlertAction *action) {
            NSString *code=field.text;
            field.text=@"";
            elichika::home::Pair pair;
            if (code.length>=72 && code.length<=73 && [code canBeConvertedToEncoding:NSASCIIStringEncoding] &&
                elichika::home::parse(std::string_view(code.UTF8String,code.length),pair) &&
                SIFASMVBindingsConnectCostume(-1,pair.port,[NSData dataWithBytes:pair.key.data() length:pair.key.size()])) return;
            dispatch_after(dispatch_time(DISPATCH_TIME_NOW,400*NSEC_PER_MSEC),dispatch_get_main_queue(),^{
                UIViewController *presenter=ElichikaHostPresenter();
                if (!presenter || presenter.presentedViewController) return;
                UIAlertController *error=[UIAlertController alertControllerWithTitle:edition
                    message:slotText(@"On Home or in a 3D MV, use a new code for this edition.",@"홈이나 3D MV에서 이 지역의 새 코드로 다시 시도하세요.",
                        @"ホームまたは3D MVで、この地域の新しいコードで再試行してください。",@"請在主頁或 3D MV 使用此地區的新代碼再試一次。")
                    preferredStyle:UIAlertControllerStyleAlert];
                [error addAction:[UIAlertAction actionWithTitle:slotText(@"OK",@"확인",@"確認",@"確定") style:UIAlertActionStyleDefault handler:nil]];
                [presenter presentViewController:error animated:YES completion:nil];
            });
        }]];
    [host presentViewController:box animated:YES completion:nil];
}

// The formation screen owns neither the host settings panel nor the stage
// sheet. Keep both controls below any sheet and never advance the game.
+ (void)formationStageTapped:(UIButton *)sender {
    if(sender.window && sender.window==formationWindow() && !sender.hidden && SIFASMVBindingsStagePicker(nil,0))[self presentStageSlots];
}
+ (void)updateFormation:(NSInteger)stageNumber missing:(NSInteger)missing {
    const BOOL canChoose=stageNumber>0;
    if(!NSThread.isMainThread)return;
    static UIButton *choose;
    static UILabel *warning;
    UIWindow *window=formationWindow();
    if(!window || (!canChoose && !missing)){
        [choose removeFromSuperview];[warning removeFromSuperview];choose=nil;warning=nil;
        previousChooser.hidden=YES;
        [previousChooser close];
        return;
    }
    previousChooser.hidden=NO;
    CGRect safe=UIEdgeInsetsInsetRect(window.bounds,window.safeAreaInsets);
    if(canChoose){
        if(!choose){
            choose=[UIButton buttonWithType:UIButtonTypeCustom];
            choose.backgroundColor=UIColor.whiteColor;choose.layer.cornerRadius=5;
            choose.layer.borderWidth=1;choose.layer.borderColor=[UIColor colorWithWhite:.75 alpha:1].CGColor;
            choose.layer.shadowOffset=CGSizeMake(0,2);choose.layer.shadowRadius=2;choose.layer.shadowOpacity=.22;
            choose.titleLabel.adjustsFontSizeToFitWidth=YES;choose.titleLabel.minimumScaleFactor=.7;
            [choose setTitleColor:stageInk() forState:UIControlStateNormal];
            [choose setTitleColor:stageGold() forState:UIControlStateHighlighted];
            [choose setTitle:slotText(@"Change stage  ▾",@"무대 바꾸기  ▾",@"ステージ変更  ▾",@"更換舞台  ▾") forState:UIControlStateNormal];
            [choose addTarget:self action:@selector(formationStageTapped:) forControlEvents:UIControlEventTouchUpInside];
            UIImageView *art=[UIImageView new];art.tag=601;art.contentMode=UIViewContentModeScaleAspectFill;
            art.clipsToBounds=YES;art.layer.cornerRadius=3;[choose addSubview:art];
        }
        if(choose.superview!=window)[window addSubview:choose];
        // Game canvas 1334 x 750. Align with the Customize / Original row,
        // below the right edge of the three stage tabs.
        CGFloat scale=MIN(CGRectGetWidth(safe)/1334.,CGRectGetHeight(safe)/750.);
        CGFloat h=41*scale,w=242*scale;
        choose.frame=CGRectIntegral(CGRectMake(CGRectGetMaxX(safe)-40*scale-w,CGRectGetMinY(safe)+198*scale,w,h));
        choose.titleLabel.font=[UIFont systemFontOfSize:21*scale weight:UIFontWeightSemibold];
        choose.contentEdgeInsets=UIEdgeInsetsMake(0,68*scale,0,4*scale);
        UIImageView *art=(UIImageView *)[choose viewWithTag:601];
        art.frame=CGRectMake(3*scale,3*scale,62*scale,35*scale);
        if(choose.tag!=stageNumber){
            choose.tag=stageNumber;art.image=stagePhoto((int)stageNumber);
            choose.accessibilityValue=syncedStageName((int)stageNumber);
        }
    } else { [choose removeFromSuperview];choose=nil; }
    if(!missing){[warning removeFromSuperview];warning=nil;return;}
    if(!warning){
        warning=[UILabel new];warning.numberOfLines=0;
        warning.font=[UIFont boldSystemFontOfSize:14];warning.textAlignment=NSTextAlignmentCenter;
        warning.textColor=UIColor.whiteColor;warning.backgroundColor=[UIColor colorWithWhite:.08 alpha:.92];
        warning.layer.cornerRadius=10;warning.clipsToBounds=YES;warning.userInteractionEnabled=NO;
    }
    if(warning.superview!=window)[window addSubview:warning];
    if(warning.tag!=missing){
        warning.tag=missing;
        NSMutableArray *parts=[NSMutableArray array];
        if(missing&1)[parts addObject:slotText(@"Audio",@"음원",@"音源",@"音樂")];
        if(missing&2)[parts addObject:slotText(@"3D MV",@"3D MV",@"3D MV",@"3D MV")];
        if(missing&4)[parts addObject:slotText(@"Stage",@"무대",@"ステージ",@"舞台")];
        NSString *format=(missing&16)?
            slotText(@"Downloading · %@",@"다운로드 중 · %@",@"ダウンロード中 · %@",@"下載中 · %@"):
            slotText(@"Download failed · %@\nCheck the server and storage, then reopen formation.",
            @"다운로드 실패 · %@\n서버 연결과 저장 공간을 확인한 뒤 편성을 다시 열어 주세요.",
            @"ダウンロード失敗 · %@\n接続と空き容量を確認して編成を開き直してください。",
            @"下載失敗 · %@\n請檢查伺服器和儲存空間後重新開啟編隊。");
        warning.text=parts.count?[NSString stringWithFormat:format,[parts componentsJoinedByString:@" · "]]:
            slotText(@"Cannot check MV data. Reopen formation.",@"MV 자료 확인 실패 · 편성 화면을 다시 열어 주세요.",
                     @"MVデータを確認できません。編成画面を開き直してください。",@"無法確認 MV 資料，請重新開啟編隊畫面。");
    }
    CGFloat w=MIN(480,CGRectGetWidth(safe)-24);
    CGFloat h=ceil([warning sizeThatFits:CGSizeMake(w-20,CGFLOAT_MAX)].height)+16;
    warning.frame=CGRectMake(CGRectGetMidX(safe)-w/2,CGRectGetMaxY(safe)-h-6,w,h);
}

+ (NSString *)exportStageName:(int)number { return syncedStageName(number); }
+ (NSString *)stageSlotsTitle {
    return slotText(@"SIFAC stage in formation",@"편성 화면의 SIFAC 무대",@"編成画面のSIFACステージ",@"編隊畫面的 SIFAC 舞台");
}
+ (void)presentStageSlots {
    if (!NSThread.isMainThread) { dispatch_async(dispatch_get_main_queue(), ^{ [self presentStageSlots]; }); return; }
    UIWindow *window=formationWindow();
    if (!window) return;
    static __weak SIFASMVCheckPanel *previous;
    [previous removeFromSuperview];
    SIFASMVCheckPanel *panel=[[SIFASMVCheckPanel alloc] initWithFrame:window.bounds];
    panel.autoresizingMask=UIViewAutoresizingFlexibleWidth|UIViewAutoresizingFlexibleHeight;
    [window addSubview:panel]; previous=panel;
    __weak SIFASMVCheckPanel *weakPanel=panel;
    void (^close)(UIView *)=^(__unused UIView *source) { [weakPanel removeFromSuperview]; };
    NSString *closeText=slotText(@"Close",@"닫기",@"閉じる",@"關閉");
    NSString *title=[self stageSlotsTitle];
    BOOL (^busy)(void)=^BOOL{
        return [self shared]->_running||[SIFASMVExportStatus()[@"busy"] boolValue]||
                UIApplication.sharedApplication.applicationState!=UIApplicationStateActive;
    };
    NSDictionary *state=busy()?nil:SIFASMVBindingsStagePicker(nil,0);
    if (!state) {
        NSString *help=slotText(@"Open a SIFAC song's MV formation screen and wait for loading or exporting to finish. Then try again.",
            @"SIFAC 곡의 MV 편성 화면에서 로딩과 내보내기가 끝난 뒤 다시 열어 주세요.",
            @"SIFAC楽曲のMV編成画面で、読み込みや書き出しが終わってからもう一度開いてください。",
            @"請在 SIFAC 歌曲的 MV 編隊畫面等待載入或匯出完成，再重新開啟。");
        [panel showForm:title text:help buttons:@[closeText] actions:@[close]]; return;
    }
    [panel removeFromSuperview];

    if(previousChooser.saving)return;
    [previousChooser removeFromSuperview];
    ELStageChooser *chooser=[[ELStageChooser alloc] initWithFrame:window.bounds];
    chooser.busy=busy;previousChooser=chooser;
    [window addSubview:chooser];[chooser open:state];
}
+ (NSString *)deviceCheckTitle { return ELMVCheckText(Say::Title); }
+ (void)presentDeviceCheck {
    if (!NSThread.isMainThread) { dispatch_async(dispatch_get_main_queue(), ^{ [self presentDeviceCheck]; }); return; }
    [[self shared] present];
}
@end

__attribute__((constructor)) static void SIFASMVDeviceCheckAtLaunch() {
    @autoreleasepool {
        [NSNotificationCenter.defaultCenter addObserverForName:UIApplicationDidFinishLaunchingNotification object:nil
            queue:nil usingBlock:^(__unused NSNotification *note) { [SIFASMVDeviceCheck.shared lookForUnfinished]; }];
    }
}
#endif
