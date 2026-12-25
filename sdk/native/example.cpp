#include "magister_sdk.hpp"
#include <iostream>
#include <string>

int main(int argc, char **argv) {
    if (argc != 2) return 1;
    magister::Publisher pub(argv[1]);
    if (!pub || pub.heartbeat() || pub.seed("not JSON")) return 2;
    auto base = pub.seed(R"({"size":[400,240],"children":[
        {"key":"file.export","role":"button","name":"Export","box":[20,40,100,32]},
        {"key":"private","role":"text","name":"Private caption","sensitive":true}]})");
    if (base != 1 || !pub.heartbeat()) return 3;
    std::cout << "ready" << std::endl;
    std::string command;
    if (!std::getline(std::cin, command) || command != "edit") return 4;
    const auto edits = R"([{"key":"file.export","name":"Save copy"}])";
    if (pub.patch(base + 1, edits) || pub.patch(base, edits) != 2 || pub.patch(base, edits))
        return 5;
    std::cout << "updated" << std::endl;
    if (!std::getline(std::cin, command) || command != "close") return 6;
    return 0;
}
