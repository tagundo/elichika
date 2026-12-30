#import <Foundation/Foundation.h>
NS_ASSUME_NONNULL_BEGIN
typedef void (^ElichikaRuntimeReply)(NSDictionary *reply);
void ElichikaPythonStart(NSDictionary *configuration, ElichikaRuntimeReply completion);
void ElichikaPythonCall(NSString *method, ElichikaRuntimeReply completion);
void ElichikaPythonCallWithArguments(NSString *method, NSDictionary *arguments, ElichikaRuntimeReply completion);
// Private socketpair peer. The completion owns the fd when nonnegative.
void ElichikaPythonOfferHomeCostume(void (^completion)(int fd, NSData *_Nullable key));
void ElichikaPythonLifecycle(NSString *event);
NS_ASSUME_NONNULL_END
