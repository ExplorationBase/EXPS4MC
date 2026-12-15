// fallback when no OpenGL headers are installed; the helper never calls GL
#pragma once
typedef unsigned int GLenum, GLuint;
typedef int GLint, GLsizei;
typedef float GLfloat;
typedef unsigned char GLubyte, GLboolean;
