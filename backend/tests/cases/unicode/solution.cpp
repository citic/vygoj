#include <iostream>
#include <string>

int main(int argc, char* argv[]) {
  std::string line;
  if (argc > 1 && std::getline(std::cin, line)) {
    std::cout << argv[1] << std::endl << line << std::endl;
  }
  return 0;
}
