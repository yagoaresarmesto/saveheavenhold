// SPDX-License-Identifier: Apache-2.0
#include <mach-o/dyld.h>
#include <limits.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <unistd.h>

int main(void) {
    char executable[PATH_MAX], location[PATH_MAX], python[PATH_MAX], script[PATH_MAX], tools[PATH_MAX + 64];
    uint32_t size = sizeof(executable);
    if (_NSGetExecutablePath(executable, &size) || !realpath(executable, location))
        return 1;
    char *filename = strrchr(location, '/');
    if (!filename) return 1;
    *filename = '\0';
    if (snprintf(python, sizeof(python), "%s/../Resources/runtime/bin/python3.11", location) >= sizeof(python) ||
        snprintf(script, sizeof(script), "%s/../Resources/preview.py", location) >= sizeof(script) ||
        snprintf(tools, sizeof(tools), "%s/../Resources/tools:/usr/bin:/bin:/usr/sbin:/sbin", location) >= sizeof(tools))
        return 1;
    setenv("PATH", tools, 1);
    setenv("PYTHONDONTWRITEBYTECODE", "1", 1);
    setenv("PYTHONNOUSERSITE", "1", 1);
    execl(python, python, "-E", "-s", "-B", script, (char *)NULL);
    perror("Guardian Tales - Local Launcher");
    return 1;
}
