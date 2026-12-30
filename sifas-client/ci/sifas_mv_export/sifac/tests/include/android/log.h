#pragma once
// For compiling D88's Android sources on Linux (d88_reference.cpp).
enum { ANDROID_LOG_INFO=4,ANDROID_LOG_WARN,ANDROID_LOG_ERROR };
extern "C" int __android_log_print(int level,const char *tag,const char *format,...) __attribute__((format(printf,3,4)));
