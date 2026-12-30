#pragma once
#import <Foundation/Foundation.h>
#include "SIFASMVLogKeeper.hpp"

// In a source that includes this last, NSLog writes the same line as before and
// the line is also kept for the device check's report.
static inline void SIFASMVLog(NSString *format, ...) NS_FORMAT_FUNCTION(1,2);
static inline void SIFASMVLog(NSString *format, ...) {
    va_list values;
    va_start(values,format);
    NSString *line=[[NSString alloc] initWithFormat:format arguments:values];
    va_end(values);
    NSLog(@"%@",line);
    elichika::logKeeper().add(line.UTF8String ?: "");
}
#define NSLog SIFASMVLog
