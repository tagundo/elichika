#pragma once
// Declarations for compiling D88's Android sources on Linux (d88_reference.cpp).
// Android's jni.h; no Java runs there.
#include <cstdint>
#define JNIEXPORT
#define JNICALL
enum { JNI_FALSE=0,JNI_TRUE=1,JNI_OK=0,JNI_EDETACHED=-2,JNI_VERSION_1_6=0x00010006,JNI_ABORT=2 };
typedef uint8_t jboolean;typedef int8_t jbyte;typedef int16_t jshort;typedef int32_t jint;typedef int64_t jlong;typedef jint jsize;
struct _jobject {};
typedef _jobject *jobject;typedef jobject jclass,jstring,jthrowable,jarray,jbyteArray,jshortArray;
struct _jmethodID;typedef _jmethodID *jmethodID;
struct JavaVM;
struct JNIEnv {
    jint GetArrayLength(jarray);void *GetDirectBufferAddress(jobject);jlong GetDirectBufferCapacity(jobject);
    void GetByteArrayRegion(jbyteArray,jsize,jsize,jbyte *);jboolean ExceptionCheck();void ExceptionClear();
    void DeleteLocalRef(jobject);jint GetJavaVM(JavaVM **);
    const char *GetStringUTFChars(jstring,jboolean *);jsize GetStringUTFLength(jstring);void ReleaseStringUTFChars(jstring,const char *);
};
struct JavaVM { jint GetEnv(void **,jint);jint AttachCurrentThread(JNIEnv **,void *);jint DetachCurrentThread(); };
