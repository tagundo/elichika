#pragma once
// Declarations for compiling D88's Android sources on Linux (d88_reference.cpp).
// Its read-back code is never called there.
typedef unsigned GLuint,GLenum,GLbitfield;
typedef int GLint,GLsizei;
typedef long GLsizeiptr,GLintptr;
typedef unsigned char GLboolean,GLubyte;
enum { GL_NO_ERROR=0,GL_TRUE=1,GL_TEXTURE_2D=0x0DE1,GL_UNSIGNED_BYTE=0x1401,GL_RGBA=0x1908,GL_VERSION=0x1F02,
       GL_PACK_ROW_LENGTH=0x0D02,GL_PACK_SKIP_ROWS=0x0D03,GL_PACK_SKIP_PIXELS=0x0D04,GL_PACK_ALIGNMENT=0x0D05,
       GL_MAP_READ_BIT=1,GL_STREAM_READ=0x88E1,GL_PIXEL_PACK_BUFFER=0x88EB,GL_PIXEL_PACK_BUFFER_BINDING=0x88ED,
       GL_READ_FRAMEBUFFER=0x8CA8,GL_READ_FRAMEBUFFER_BINDING=0x8CAA,GL_COLOR_ATTACHMENT0=0x8CE0,GL_FRAMEBUFFER_COMPLETE=0x8CD5 };
extern "C" {
const GLubyte *glGetString(GLenum);void glGetIntegerv(GLenum,GLint *);GLenum glGetError();GLboolean glIsTexture(GLuint);
void glGenFramebuffers(GLsizei,GLuint *);void glBindFramebuffer(GLenum,GLuint);
void glFramebufferTexture2D(GLenum,GLenum,GLenum,GLuint,GLint);GLenum glCheckFramebufferStatus(GLenum);
void glDeleteFramebuffers(GLsizei,const GLuint *);void glPixelStorei(GLenum,GLint);void glBindBuffer(GLenum,GLuint);
void glReadPixels(GLint,GLint,GLsizei,GLsizei,GLenum,GLenum,void *);void glGenBuffers(GLsizei,GLuint *);
void glDeleteBuffers(GLsizei,const GLuint *);void glBufferData(GLenum,GLsizeiptr,const void *,GLenum);
void *glMapBufferRange(GLenum,GLintptr,GLsizeiptr,GLbitfield);GLboolean glUnmapBuffer(GLenum);
}
