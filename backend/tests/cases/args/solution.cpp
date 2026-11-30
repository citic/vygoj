#include <iostream>

int main(int argc, char* argv[]) {
  for (int index = 1; index < argc; ++index) {
    std::cout << argv[index] << std::endl;
  }
  return 0;
}
