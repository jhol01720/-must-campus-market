#ifndef MCM_TEST_IO_FAULTS_H
#define MCM_TEST_IO_FAULTS_H

/* Force-include ONLY when building the two fault-injection objects.
 * Load libc declarations and fortified inline wrappers before substituting
 * call sites. -Drecv=test_recv at compiler invocation time also renames libc's
 * inline function, which can then bypass the test via recv/__recv_chk. The
 * same problem affects poll. Production objects never include this header. */
#include <poll.h>
#include <sys/socket.h>
#include <unistd.h>

ssize_t test_send(int fd, const void *bytes, size_t size, int flags);
ssize_t test_recv(int fd, void *bytes, size_t size, int flags);
int test_poll(struct pollfd *fds, nfds_t count, int timeout);

#define send test_send
#define recv test_recv
#define poll test_poll

#endif
