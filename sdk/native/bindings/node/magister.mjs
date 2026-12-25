import { dlopen } from 'node:ffi';
import { isAbsolute } from 'node:path';

// The embedded interpreter requires the library to remain loaded until exit.
const libraries = new Map();
function load(path) {
    if (!isAbsolute(path)) throw new TypeError('Expected an absolute library path');
    if (!libraries.has(path)) {
        libraries.set(path, dlopen(path, {
            magister_open: { arguments: ['string'], return: 'pointer' },
            magister_seed: { arguments: ['pointer', 'string'], return: 'int64' },
            magister_patch: { arguments: ['pointer', 'int64', 'string'], return: 'int64' },
            magister_heartbeat: { arguments: ['pointer'], return: 'int32' },
            magister_close: { arguments: ['pointer'], return: 'void' },
        }));
    }
    return libraries.get(path).functions;
}

export class MagisterPublisher {
    #api;
    #handle;

    constructor(library, directory) {
        if (!isAbsolute(directory) || directory.includes('\0')) throw new TypeError('Invalid directory');
        this.#api = load(library);
        this.#handle = this.#api.magister_open(directory);
        if (!this.#handle) throw new Error('Cannot open Magister publisher');
    }

    #get() {
        if (!this.#handle) throw new Error('Magister publisher is closed');
        return this.#handle;
    }

    seed(width, height, children) {
        const json = JSON.stringify({ size: [width, height], children });
        const sequence = this.#api.magister_seed(this.#get(), json);
        if (!sequence) throw new Error('Magister rejected the seed');
        return sequence;
    }

    patch(base, edits) {
        if (typeof base !== 'bigint' || base < 1n || base > 0x7fffffffffffffffn)
            throw new TypeError('Expected a positive signed 64-bit sequence');
        const json = JSON.stringify(edits);
        if (json === undefined) throw new TypeError('Invalid edits');
        const sequence = this.#api.magister_patch(this.#get(), base, json);
        if (!sequence) throw new Error('Magister rejected the patch');
        return sequence;
    }

    heartbeat() {
        if (this.#api.magister_heartbeat(this.#get()) !== 1) throw new Error('Magister heartbeat failed');
    }

    close() {
        if (this.#handle) this.#api.magister_close(this.#handle);
        this.#handle = 0n;
    }

    [Symbol.dispose]() { this.close(); }
}
