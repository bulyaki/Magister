// The publisher speaks the same protocol as the standalone Python SDK.
// Only this trusted source is evaluated. Caller data goes through json.loads.
#include <Python.h>
#include "embedded.h"
#include "magister_sdk.h"

#include <memory>
#include <new>
#ifdef __linux__
#include <dlfcn.h>
#endif

struct magister_publisher {
    PyObject *instance;
};

namespace {
struct Decref {
    void operator()(PyObject *p) const { Py_DECREF(p); }
};
using Ref = std::unique_ptr<PyObject, Decref>;

struct InterpreterLock {
    PyGILState_STATE state = PyGILState_Ensure();
    ~InterpreterLock() {
        // Never print exceptions containing caller data or leak them into
        // another call on this thread.
        PyErr_Clear();
        PyGILState_Release(state);
    }
};

PyObject *start_runtime() {
    // Never modify an interpreter owned by the application or a plugin.
    if (Py_IsInitialized()) return nullptr;
#ifdef __linux__
    // Hosts using dlopen(RTLD_LOCAL) must also let CPython extension modules
    // resolve symbols from the already linked libpython.
    Dl_info info{};
    if (!dladdr(reinterpret_cast<void *>(&Py_Initialize), &info) ||
        !dlopen(info.dli_fname, RTLD_NOLOAD | RTLD_NOW | RTLD_GLOBAL)) return nullptr;
#endif
    PyConfig config;
    PyConfig_InitIsolatedConfig(&config);
    config.install_signal_handlers = 0;
    config.configure_c_stdio = 0;
    config.site_import = 0;
    config.write_bytecode = 0;
    PyStatus status = PyConfig_SetBytesString(&config, &config.program_name, python_executable);
    if (!PyStatus_Exception(status)) status = Py_InitializeFromConfig(&config);
    PyConfig_Clear(&config);
    if (PyStatus_Exception(status)) return nullptr;

    PyObject *module = PyModule_New("_magister_embedded");
    if (module) {
        auto *globals = PyModule_GetDict(module);
        Ref loaded(PyRun_String(publisher_source, Py_file_input, globals, globals));
        if (!loaded) Py_CLEAR(module);
    }
    // Keep the isolated runtime and module for the process lifetime. Repeated
    // finalization can invalidate CPython extensions in other loaded libraries.
    PyErr_Clear();
    PyEval_SaveThread();
    return module;
}

PyObject *runtime() {
    static PyObject *const module = start_runtime();
    return module;
}

PyObject *text(const char *s, size_t maximum) {
    size_t n = 0;
    while (n <= maximum && s[n]) ++n;
    return n > maximum ? nullptr : PyUnicode_DecodeUTF8(s, static_cast<Py_ssize_t>(n), "strict");
}

int64_t publish(magister_publisher *p, int64_t base, const char *json) {
    if (!p || !json) return 0;
    InterpreterLock lock;
    Ref string(text(json, 1U << 20));
    if (!string) return 0;
    Ref parser(PyObject_GetAttrString(runtime(), "json"));
    if (!parser) return 0;
    Ref payload(PyObject_CallMethod(parser.get(), "loads", "(O)", string.get()));
    if (!payload) return 0;
    Ref result;
    if (base == 0) {
        if (!PyDict_Check(payload.get()) || PyDict_Size(payload.get()) != 2) return 0;
        auto *size = PyDict_GetItemString(payload.get(), "size");
        auto *children = PyDict_GetItemString(payload.get(), "children");
        if (!size || !children) return 0;
        result.reset(PyObject_CallMethod(p->instance, "seed", "(OO)", size, children));
    } else {
        result.reset(PyObject_CallMethod(p->instance, "patch", "(LO)",
                                         static_cast<long long>(base), payload.get()));
    }
    if (!result) return 0;
    const auto sequence = PyLong_AsLongLong(result.get());
    return sequence > 0 ? sequence : 0;
}
} // namespace

magister_publisher *MAGISTER_CALL magister_open(const char *directory) {
    if (!directory || !runtime()) return nullptr;
    auto publisher = std::unique_ptr<magister_publisher>(new (std::nothrow) magister_publisher{});
    if (!publisher) return nullptr;
    InterpreterLock lock;
    Ref path(text(directory, 8192));
    if (!path) return nullptr;
    publisher->instance = PyObject_CallMethod(runtime(), "Publisher", "(O)", path.get());
    return publisher->instance ? publisher.release() : nullptr;
}

int64_t MAGISTER_CALL magister_seed(magister_publisher *p, const char *json) {
    return publish(p, 0, json);
}

int64_t MAGISTER_CALL magister_patch(magister_publisher *p, int64_t base, const char *json) {
    return base > 0 ? publish(p, base, json) : 0;
}

int MAGISTER_CALL magister_heartbeat(magister_publisher *p) {
    if (!p) return 0;
    InterpreterLock lock;
    Ref result(PyObject_CallMethod(p->instance, "heartbeat", nullptr));
    return result ? 1 : 0;
}

void MAGISTER_CALL magister_close(magister_publisher *p) {
    if (!p) return;
    InterpreterLock lock;
    Ref result(PyObject_CallMethod(p->instance, "close", nullptr));
    Py_DECREF(p->instance);
    delete p;
}
