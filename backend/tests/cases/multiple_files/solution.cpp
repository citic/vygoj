#include <iostream>

#include "adder.hpp"

int main() {
  long first = 0, second = 0;
  if (std::cin >> first >> second) {
    std::cout << add(first, second) << std::endl;
  }
  return 0;
}
