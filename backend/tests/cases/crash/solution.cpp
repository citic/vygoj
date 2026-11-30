#include <iostream>
#include <stdexcept>

int main() {
  throw std::runtime_error("crash");
  std::cout << "ok" << std::endl;
  return 0;
}
