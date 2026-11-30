#include <iostream>

int main() {
  long first = 0, second = 0;
  if (std::cin >> first >> second) {
    std::cout << first + second + 1 << std::endl;
  }
  return 0;
}
